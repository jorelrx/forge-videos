"""Orçamento da sessão e execução registrada de ferramentas da Mente do canal."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass

from pydantic import BaseModel, ValidationError

from forge.domain.mente_canal import Uso, custo_usd
from forge.infrastructure.logging import get_logger

log = get_logger(__name__)

LIMITE_SAIDA = 8000

# Ferramentas que só escrevem na memória da própria Mente: não chamam modelo,
# não gastam cota nem tocam nada fora dela. Quando a resposta que as pede é a
# mesma que estoura o orçamento, elas ainda rodam: o uso dessa resposta já foi
# pago, e descartar o relatório deixava o ciclo sem prestação de contas.
FERRAMENTAS_DE_FECHO = frozenset({"emitir_relatorio", "gravar_nota"})


class LimitesOrcamento(BaseModel):
    max_ferramentas: int
    max_tokens: int
    max_custo_usd: float
    custo_dia_restante_usd: float
    max_cota: int  # unidades da YouTube Data API por sessão


class Orcamento:
    def __init__(
        self,
        limites: LimitesOrcamento,
        modelo: str,
        preco: tuple[float, float] | None = None,
    ) -> None:
        self._limites = limites
        self._modelo = modelo
        self._preco = preco  # sobrescrito pelo operador; senão a tabela do domínio
        self._entrada = 0
        self._saida = 0
        self._ferramentas = 0
        self._cota = 0
        self._custo: float | None = 0.0

    def registrar_modelo(self, entrada: int, saida: int) -> float | None:
        """Soma o uso de uma chamada e devolve o custo dela (`None` sem preço)."""
        self._entrada += entrada
        self._saida += saida
        c = custo_usd(self._modelo, entrada, saida, self._preco)
        # Sem preço é só fallback defensivo: o preparo recusa modelo sem preço.
        if c is None:
            self._custo = None
        elif self._custo is not None:
            self._custo += c
        return c

    def registrar_ferramenta(self) -> None:
        self._ferramentas += 1

    def registrar_cota(self, unidades: int) -> None:
        self._cota += unidades

    @property
    def uso(self) -> Uso:
        return Uso(
            tokens_entrada=self._entrada,
            tokens_saida=self._saida,
            custo_usd=self._custo,
            ferramentas=self._ferramentas,
            cota=self._cota,
        )

    def esgotado(self) -> str | None:
        lim = self._limites
        if self._ferramentas >= lim.max_ferramentas:
            return "ferramentas"
        if self._cota >= lim.max_cota:
            return "cota_youtube"
        if self._entrada + self._saida >= lim.max_tokens:
            return "tokens"
        if self._custo is not None and self._custo >= lim.max_custo_usd:
            return "custo_ciclo"
        if self._custo is not None and self._custo >= lim.custo_dia_restante_usd:
            return "custo_dia"
        return None


@dataclass(frozen=True)
class Ferramenta:
    nome: str
    descricao: str
    entrada: type[BaseModel]
    executar: Callable[[BaseModel], object]


class RecusaRegra(Exception):
    def __init__(self, codigo: str, mensagem: str = "") -> None:
        super().__init__(mensagem or codigo)
        self.codigo = codigo


def _normalizar(saida: object) -> object:
    """Reduz a saída a JSON puro, para gravar e enviar sem poder falhar depois."""
    return json.loads(json.dumps(saida, ensure_ascii=False, default=str))


def _texto_para_modelo(saida: object) -> str:
    texto = json.dumps(saida, ensure_ascii=False)
    if len(texto) > LIMITE_SAIDA:
        n = len(texto)
        marcador = f"{chr(10)}…[truncado: {n} caracteres; íntegra no log]"
        texto = texto[:LIMITE_SAIDA] + marcador
    return texto


def executar_ferramenta(
    repo,
    sessao_id: str,
    ferramentas: dict[str, Ferramenta],
    nome: str,
    argumentos: dict,
) -> str:
    inicio = time.monotonic()
    estado = "ok"
    ferramenta = ferramentas.get(nome)
    if ferramenta is None:
        estado = "erro"
        saida: object = {"erro": "ferramenta_desconhecida", "nome": nome}
    else:
        try:
            entrada = ferramenta.entrada.model_validate(argumentos)
        except ValidationError as e:
            estado = "erro"
            saida = {
                "erro": "argumentos_invalidos",
                "detalhes": e.errors(include_url=False, include_context=False),
            }
        else:
            try:
                saida = ferramenta.executar(entrada)
            except RecusaRegra as e:
                estado = "recusado"
                saida = {"recusado": e.codigo, "mensagem": str(e)}
            except Exception as e:  # noqa: BLE001 - o erro volta ao modelo, não derruba a sessão
                estado = "erro"
                saida = {"erro": "falha_ferramenta", "tipo": type(e).__name__, "mensagem": str(e)}
                log.warning("mente_canal_ferramenta_falhou", ferramenta=nome, tipo=type(e).__name__)
    saida = _normalizar(saida)
    duracao_ms = int((time.monotonic() - inicio) * 1000)
    repo.adicionar_passo(sessao_id, nome, argumentos, saida, estado, duracao_ms)
    return _texto_para_modelo(saida)


def registrar_chamada_invalida(
    repo,
    sessao_id: str,
    nome: str | None,
    argumentos_brutos: object,
    erro: object,
) -> str:
    """Grava a chamada que o provider não conseguiu interpretar e devolve o erro ao modelo.

    Mesmo destino de `executar_ferramenta` (passo `erro` com `argumentos_invalidos`),
    para o modelo corrigir os argumentos em vez de a chamada sumir em silêncio.
    """
    saida = _normalizar({"erro": "argumentos_invalidos", "detalhes": erro})
    entrada = _normalizar({"argumentos_brutos": argumentos_brutos})
    repo.adicionar_passo(sessao_id, nome or "desconhecida", entrada, saida, "erro", 0)
    return _texto_para_modelo(saida)
