"""Registrador das chamadas ao modelo de uma etapa.

Cada processo de etapa instala um `RegistradorChamadas` num ContextVar; quem
chama o modelo abre `registrar_chamada(...)`, e a entrada completa (mensagens,
resposta, raciocínio, tokens) vai para `<run>/chamadas/NNN-<etapa>-<no>.json`
enquanto um evento leve `llm.call` segue pelo canal de eventos. Sem registrador
instalado nada é gravado. Falha de gravação nunca derruba a chamada.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from forge.infrastructure.logging import get_logger
from forge.services.redacao import Redactor

logger = get_logger(__name__)

PASTA = "chamadas"
TAMANHO_PREVIA = 280
_PADRAO_ID = re.compile(r"^\d{3,}$")
_PADRAO_ARQUIVO = re.compile(r"^(\d{3,})-.*\.json$")
_PAPEIS = {"human": "user", "ai": "assistant", "system": "system"}
_CAMPOS_PESADOS = ("mensagens", "resposta", "estruturado", "raciocinio")


class ChamadaIlegivel(ValueError):
    """Arquivo de chamada existe mas não é JSON de objeto."""


@dataclass(frozen=True)
class RegistradorChamadas:
    run_dir: Path
    etapa: str
    tentativa_etapa: int
    emit: Callable[..., None] | None
    redactor: Redactor
    provider: str | None = None


_registrador: ContextVar[RegistradorChamadas | None] = ContextVar(
    "forge_registrador_chamadas", default=None
)
_no_atual: ContextVar[tuple[str, int | None] | None] = ContextVar(
    "forge_no_do_grafo", default=None
)


@contextmanager
def instalar_registrador(registrador: RegistradorChamadas) -> Iterator[None]:
    token = _registrador.set(registrador)
    try:
        yield
    finally:
        _registrador.reset(token)


def registrador_atual() -> RegistradorChamadas | None:
    return _registrador.get()


@contextmanager
def no_do_grafo(no: str, rodada: int | None) -> Iterator[None]:
    token = _no_atual.set((no, rodada))
    try:
        yield
    finally:
        _no_atual.reset(token)


def emitir_progresso(mensagem: str, *, level: str = "info", **payload: Any) -> None:
    reg = _registrador.get()
    if reg is None or reg.emit is None:
        return
    try:
        reg.emit(kind="stage.progress", level=level, message=mensagem, payload=payload)
    except Exception as e:  # progresso nunca derruba a etapa
        logger.warning("progresso_nao_emitido", etapa=reg.etapa, erro=str(e))


def _slug(texto: str | None) -> str:
    return re.sub(r"[^a-z0-9_-]", "", (texto or "").lower())[:40]


def _conteudo(valor: Any) -> str:
    if isinstance(valor, str):
        return valor
    return json.dumps(valor, ensure_ascii=False, default=str)


def _mensagens(mensagens: Any) -> list[dict[str, str]]:
    saida = []
    for m in mensagens:
        tipo = getattr(m, "type", None)
        saida.append(
            {
                "papel": _PAPEIS.get(tipo, str(tipo)),
                "conteudo": _conteudo(getattr(m, "content", m)),
            }
        )
    return saida


def _tokens(raw: Any) -> dict[str, int] | None:
    uso = getattr(raw, "usage_metadata", None)
    if not isinstance(uso, dict) or "input_tokens" not in uso:
        return None
    return {"entrada": uso.get("input_tokens"), "saida": uso.get("output_tokens")}


def _meta(raw: Any) -> dict:
    meta = getattr(raw, "response_metadata", None)
    return meta if isinstance(meta, dict) else {}


def _openai_compativel_local(model: Any) -> bool:
    """`ChatOpenAI` apontado para outro servidor que não a OpenAI (LM Studio).

    O LM Studio usa o mesmo `ChatOpenAI` do provider `openai`, que grava
    `model_provider="openai"` na resposta; só o endereço do servidor separa os
    dois. Sem endereço próprio, o cliente fala com a OpenAI.
    """
    base = getattr(model, "openai_api_base", None)
    return isinstance(base, str) and bool(base) and "api.openai.com" not in base


def _provider(meta: dict, model: Any, padrao: str | None) -> str | None:
    if meta.get("provider"):
        return meta["provider"]
    if _openai_compativel_local(model):
        return "lm-studio"
    return meta.get("model_provider") or padrao


def _estruturado(valor: Any) -> Any:
    if valor is None:
        return None
    dump = getattr(valor, "model_dump", None)
    if callable(dump):
        try:
            return dump(mode="json")
        except Exception:
            return str(valor)
    try:
        json.dumps(valor)
        return valor
    except (TypeError, ValueError):
        return str(valor)


def _proximo_numero(pasta: Path) -> int:
    maior = 0
    for p in pasta.iterdir():
        m = _PADRAO_ARQUIVO.match(p.name)
        if m:
            maior = max(maior, int(m.group(1)))
    return maior + 1


class ChamadaEmCurso:
    def __init__(self, registrador, model, mensagens, no, subfase, schema) -> None:
        self._reg: RegistradorChamadas | None = registrador
        self._model = model
        self._mensagens_brutas = mensagens
        self._no_arg = no
        self.subfase = subfase
        self.schema = schema
        self._inicio = time.monotonic()
        self._inicio_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self._tentativas: list[dict] = []
        self.raw: Any = None
        self.estruturado: Any = None
        self.concluida = False

    def tentativa(self, max_tokens: int | None, raw: object) -> None:
        self._tentativas.append(
            {
                "max_tokens": max_tokens,
                "tokens": _tokens(raw),
                "finish_reason": _meta(raw).get("finish_reason"),
            }
        )

    def concluir(self, raw: object, estruturado: object | None = None) -> None:
        self.raw = raw
        self.estruturado = estruturado
        self.concluida = True

    def _montar(self, erro: BaseException | None) -> dict:
        reg = self._reg
        atual = _no_atual.get()
        no = atual[0] if atual else self._no_arg
        rodada = atual[1] if atual else None
        raw = self.raw
        meta = _meta(raw)
        resposta = raciocinio = None
        # Modelo falso de teste devolve o objeto já parseado, sem `.content`.
        if raw is not None and hasattr(raw, "content"):
            from forge.llms.model import extract_thinking
            from forge.llms.parsing import _texto

            resposta = _texto(raw)
            raciocinio = extract_thinking(raw) or None
        modelo = (
            meta.get("model_name")
            or getattr(self._model, "model_name", None)
            or getattr(self._model, "model", None)
        )
        return {
            "etapa": reg.etapa,
            "tentativa_etapa": reg.tentativa_etapa,
            "no": no,
            "subfase": self.subfase,
            "rodada": rodada,
            "provider": _provider(meta, self._model, reg.provider),
            "modelo": modelo if isinstance(modelo, str) else None,
            "schema": self.schema,
            "inicio": self._inicio_iso,
            "duracao_ms": int((time.monotonic() - self._inicio) * 1000),
            "tokens": _tokens(raw),
            "finish_reason": meta.get("finish_reason"),
            "tentativas": self._tentativas,
            "desfecho": "erro" if erro else "ok",
            "erro": f"{type(erro).__name__}: {erro}" if erro else None,
            "previa": (resposta or (str(erro) if erro else "") or "")[:TAMANHO_PREVIA],
            "mensagens": _mensagens(self._mensagens_brutas),
            "resposta": resposta,
            "raciocinio": raciocinio,
            "estruturado": _estruturado(self.estruturado),
        }

    def _gravar(self, erro: BaseException | None) -> None:
        reg = self._reg
        if reg is None:
            return
        no = None
        try:
            entrada = reg.redactor.clean(self._montar(erro))
            no = entrada["no"]
            slug = _slug(no or self.subfase) or "chamada"
            etapa = _slug(reg.etapa) or "etapa"
            pasta = reg.run_dir / PASTA
            pasta.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=pasta, suffix=".tmp")
            os.close(fd)
            try:
                n = _proximo_numero(pasta)
                while True:
                    nome = f"{n:03d}-{etapa}-{slug}.json"
                    entrada["id"] = f"{n:03d}"
                    entrada["arquivo"] = f"{PASTA}/{nome}"
                    with open(tmp, "w", encoding="utf-8") as f:
                        json.dump(entrada, f, ensure_ascii=False, indent=2)
                    try:
                        os.link(tmp, pasta / nome)
                        break
                    except FileExistsError:
                        n += 1
                    except OSError:
                        # Sem hard link neste sistema de arquivos: criação
                        # exclusiva do arquivo final, mesma garantia de não
                        # sobrescrever.
                        try:
                            with open(pasta / nome, "x", encoding="utf-8") as f:
                                json.dump(entrada, f, ensure_ascii=False, indent=2)
                            break
                        except FileExistsError:
                            n += 1
            finally:
                Path(tmp).unlink(missing_ok=True)
            self._emitir(entrada)
        except Exception as e:
            logger.warning(
                "chamada_modelo_nao_registrada",
                etapa=reg.etapa,
                no=no,
                erro=str(e),
            )

    def _emitir(self, entrada: dict) -> None:
        reg = self._reg
        if reg is None or reg.emit is None:
            return
        tokens = entrada["tokens"]
        saida = tokens.get("saida") if tokens else None
        partes = [
            entrada["no"],
            entrada["subfase"],
            f"{entrada['duracao_ms'] / 1000:.0f} s",
            f"{saida:,}".replace(",", ".") + " tokens" if saida is not None else None,
        ]
        if entrada["desfecho"] == "erro":
            partes.append("erro")
        payload = {
            k: entrada[k]
            for k in (
                "arquivo", "etapa", "no", "subfase", "rodada", "provider",
                "modelo", "duracao_ms", "tokens", "desfecho", "previa",
            )
        }
        payload["chamada_id"] = entrada["id"]
        reg.emit(
            kind="llm.call",
            level="error" if entrada["desfecho"] == "erro" else "info",
            message=" · ".join(p for p in partes if p),
            payload=payload,
        )


@contextmanager
def registrar_chamada(
    model: Any,
    mensagens: Any,
    *,
    no: str | None = None,
    subfase: str | None = None,
    schema: str | None = None,
) -> Iterator[ChamadaEmCurso]:
    chamada = ChamadaEmCurso(_registrador.get(), model, mensagens, no, subfase, schema)
    try:
        yield chamada
    except BaseException as e:
        chamada._gravar(e)
        raise
    else:
        if chamada.concluida:
            chamada._gravar(None)


def _ler_arquivo(caminho: Path) -> dict:
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError) as e:
        raise ChamadaIlegivel(f"{caminho.name}: {e}") from e
    if not isinstance(dados, dict):
        raise ChamadaIlegivel(f"{caminho.name}: não é um objeto JSON")
    return dados


def listar_chamadas(run_dir: Path) -> list[dict]:
    pasta = Path(run_dir) / PASTA
    if not pasta.is_dir():
        return []
    achados = []
    for p in pasta.iterdir():
        m = _PADRAO_ARQUIVO.match(p.name)
        if m:
            achados.append((int(m.group(1)), p))
    itens = []
    for _, p in sorted(achados):
        try:
            dados = _ler_arquivo(p)
        except (ChamadaIlegivel, OSError):
            logger.warning("chamada_ilegivel", arquivo=p.name)
            continue
        tamanhos = {}
        for campo in _CAMPOS_PESADOS:
            valor = dados.pop(campo, None)
            if valor is not None:
                tamanhos[campo] = len(_conteudo(valor))
        dados["tamanhos"] = tamanhos
        itens.append(dados)
    return itens


def ler_chamada(run_dir: Path, chamada_id: str) -> dict:
    if not _PADRAO_ID.fullmatch(chamada_id):
        raise ValueError(f"id de chamada inválido: {chamada_id!r}")
    achados = sorted((Path(run_dir) / PASTA).glob(f"{chamada_id}-*.json"))
    if not achados:
        raise FileNotFoundError(chamada_id)
    return _ler_arquivo(achados[0])
