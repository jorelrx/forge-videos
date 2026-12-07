"""Marcos do diário de atividades do canal: o que o sistema fez, por canal."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, tzinfo
from typing import Any, Literal

from forge.domain.edicao import CHAVE_CAUDA, CHAVE_PALAVRAS
from forge.domain.fluxo_geracao import FLUXO_PADRAO, versao_fluxo
from forge.domain.formato import formato_da_run
from forge.domain.mente_canal_agentes import ROTULO_AGENTE

Categoria = Literal["producao", "publicacao", "mente", "decisao", "fluxo", "estudo"]
Ator = Literal["criador", "mente", "sistema"]
EstadoMarco = Literal["ok", "falha", "atencao"]
Origem = Literal["ao_vivo", "retroativo"]

# Conjunto fechado: tipo desconhecido levanta na construção do marco.
TIPOS: dict[str, Categoria] = {
    "video.criado": "producao",
    "video.concluido": "producao",
    "video.falhou": "producao",
    "video.cancelado": "producao",
    "video.editado": "producao",
    "etapa.refeita": "producao",
    "publicacao.enviada": "publicacao",
    "publicacao.agendada": "publicacao",
    "publicacao.falhou": "publicacao",
    "publicacao.agendamento_cancelado": "publicacao",
    "desempenho.registrado": "publicacao",
    "shorts.lote_gerado": "producao",
    "shorts.lote_falhou": "producao",
    "shorts.proposta_aprovada": "producao",
    "shorts.proposta_descartada": "producao",
    "pauta.aprovada": "producao",
    "mente.ativada": "mente",
    "mente.pausada": "mente",
    "mente.retomada": "mente",
    "mente.sessao_concluida": "mente",
    "mente.sessao_falhou": "mente",
    "mente.orcamento_esgotado": "mente",
    "decisao.criada": "decisao",
    "decisao.aprovada": "decisao",
    "decisao.recusada": "decisao",
    "decisao.dispensada": "decisao",
    "fluxo.criado": "fluxo",
    "fluxo.aprovado": "fluxo",
    "fluxo.rebaixado": "fluxo",
    "referencia.adicionada": "estudo",
    "referencia.aceita": "estudo",
    "referencia.descartada": "estudo",
    "referencia.removida": "estudo",
    "licao.registrada": "estudo",
}


def instante(quando: datetime) -> str:
    """UTC com microssegundos sempre presentes: a ordem do texto é a ordem do tempo."""
    if quando.tzinfo is None:
        raise ValueError("instante exige data com fuso")
    return quando.astimezone(UTC).isoformat(timespec="microseconds")


def ler_instante(texto: str) -> datetime:
    """Lê texto ISO (sufixo `Z` ou offset, com ou sem microssegundos) como UTC."""
    lido = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    if lido.tzinfo is None:
        return lido.replace(tzinfo=UTC)
    return lido.astimezone(UTC)


@dataclass(frozen=True)
class Marco:
    tipo: str
    identificador: str
    canal_id: str | None
    titulo: str
    ocorrido_em: datetime
    ator: Ator | None = None
    conta_id: str | None = None
    run_id: str | None = None
    sessao_id: str | None = None
    fluxo_id: str | None = None
    versao: str | None = None
    detalhe: dict[str, Any] = field(default_factory=dict)
    estado: EstadoMarco | None = None
    origem: Origem = "ao_vivo"

    def __post_init__(self) -> None:
        if self.tipo not in TIPOS:
            raise ValueError(f"tipo de marco desconhecido: {self.tipo!r}")
        if not self.titulo.strip():
            raise ValueError("marco sem título")
        if self.ocorrido_em.tzinfo is None:
            raise ValueError("ocorrido_em exige fuso")

    @property
    def chave(self) -> str:
        return f"{self.tipo}:{self.identificador}"

    @property
    def categoria(self) -> Categoria:
        return TIPOS[self.tipo]


# ---------------------------------------------------------------------------
# Construtores de marco. Puros: recebem o que a ação já sabe e devolvem o Marco;
# quem grava (`registrar`) fica em services/.
# ---------------------------------------------------------------------------

# Igual a services.mente_canal_plano.MARCA_MENTE (o teste confere); domain não importa de services.
MARCA_MENTE_NO_SNAPSHOT = "mente_canal"

ROTULO_ETAPA: dict[str, str] = {
    "preparacao": "preparação",
    "pesquisa": "pesquisa",
    "roteiro": "roteiro",
    "plano_midia": "plano de mídia",
    "audio": "áudio",
    "imagens": "imagens",
    "montagem": "montagem",
    "validacao": "validação",
}
# O marco de uma sessão de agente diz o agente ("Produtor concluído", "Analista falhou").
ROTULO_SESSAO = {
    **ROTULO_AGENTE,
    "ciclo_diario": "Ciclo diário",
    "ciclo_semanal": "Ciclo semanal",
    "ciclo_manual": "Ciclo manual",
    "pedido_video": "Pedido de vídeo",
}

LIMITE_TEXTO = 200
LIMITE_NOTA = 120


def _cortar(texto: str | None, limite: int = LIMITE_TEXTO) -> str | None:
    """Texto de fora entra cortado, com reticências; vazio vira None."""
    if texto is None:
        return None
    texto = str(texto).strip()
    if not texto:
        return None
    return texto if len(texto) <= limite else texto[: limite - 1].rstrip() + "…"


def _detalhe(texto: str | None, notas: Sequence[str | None] = (), **crus: Any) -> dict[str, Any]:
    """Forma única do detalhe: frase de apoio, notas curtas já prontas e campos crus do tipo."""
    return {"texto": _cortar(texto), "notas": [n for n in notas if n], **crus}


def _quando(valor: datetime | str | None) -> str | None:
    """Data para dentro do detalhe: texto ISO como veio, datetime por `instante()` (sem fuso vale UTC)."""
    if isinstance(valor, datetime):
        return instante(valor if valor.tzinfo else valor.replace(tzinfo=UTC))
    return valor


def ator_da_execucao(snapshot: Mapping[str, Any]) -> Ator:
    return "mente" if MARCA_MENTE_NO_SNAPSHOT in snapshot else "criador"


def sessao_da_execucao(snapshot: Mapping[str, Any]) -> str | None:
    marca = snapshot.get(MARCA_MENTE_NO_SNAPSHOT)
    if isinstance(marca, Mapping) and marca.get("sessao_id"):
        return str(marca["sessao_id"])
    return None


def fluxo_da_execucao(snapshot: Mapping[str, Any]) -> tuple[str | None, str | None, str | None]:
    """(id, versão, nome) do fluxo da execução; sem fluxo legível é o padrão."""
    fluxo = snapshot.get("fluxo_geracao")
    if not isinstance(fluxo, Mapping) or not fluxo.get("id"):
        return (FLUXO_PADRAO, None, "Padrão")
    instrucoes = fluxo.get("instrucoes")
    versao = versao_fluxo(instrucoes) if isinstance(instrucoes, str) and instrucoes.strip() else None
    return (str(fluxo["id"]), versao, str(fluxo.get("nome") or fluxo["id"]))


def nome_do_formato(snapshot: Mapping[str, Any]) -> str:
    try:
        return "Short" if formato_da_run(snapshot) == "short" else "Vídeo longo"
    except ValueError:
        return "Vídeo longo"


def _formato_cru(snapshot: Mapping[str, Any]) -> str:
    return "short" if nome_do_formato(snapshot) == "Short" else "longo"


def duracao_curta(segundos: float) -> str:
    total = round(segundos)
    if total < 60:
        return f"{total} s"
    minutos, resto = divmod(total, 60)
    if total < 600:
        return f"{minutos} min {resto} s" if resto else f"{minutos} min"
    if total < 3600:
        return f"{minutos} min"
    horas, minutos = divmod(total // 60, 60)
    return f"{horas} h {minutos} min" if minutos else f"{horas} h"


def _rotulo_etapa(etapa: str) -> str:
    return ROTULO_ETAPA.get(etapa, etapa)


def _marco_de_execucao(
    tipo: str, identificador: str, run_id: str, canal_id: str, titulo: str, quando: datetime,
    snapshot: Mapping[str, Any], detalhe: dict[str, Any], *, ator: Ator | None,
    estado: EstadoMarco | None = None, conta_id: str | None = None, origem: Origem = "ao_vivo",
) -> Marco:
    """Marco ligado a uma execução: sessão e fluxo saem do snapshot."""
    fluxo_id, versao, _ = fluxo_da_execucao(snapshot)
    return Marco(
        tipo, identificador, canal_id, titulo, quando,
        ator=ator, conta_id=conta_id, run_id=run_id,
        sessao_id=sessao_da_execucao(snapshot), fluxo_id=fluxo_id, versao=versao,
        detalhe=detalhe, estado=estado, origem=origem,
    )


def _nota_fluxo(snapshot: Mapping[str, Any]) -> str:
    return f"fluxo {fluxo_da_execucao(snapshot)[2]}"


def marco_video_criado(
    run_id: str, canal_id: str, tema: str | None, snapshot: Mapping[str, Any], quando: datetime,
    conta_id: str | None = None, *, origem: Origem = "ao_vivo",
) -> Marco:
    via = "pauta" if "pauta_aprovada" in snapshot else "short_derivado" if "proposta_short" in snapshot else "direto"
    return _marco_de_execucao(
        "video.criado", run_id, run_id, canal_id, f"{nome_do_formato(snapshot)} entrou na fila", quando, snapshot,
        _detalhe(tema, [_nota_fluxo(snapshot)], formato=_formato_cru(snapshot), via=via),
        ator=ator_da_execucao(snapshot), conta_id=conta_id, origem=origem,
    )


def marco_video_concluido(
    run_id: str, canal_id: str, tema: str | None, snapshot: Mapping[str, Any], concluido_em: datetime,
    *, origem: Origem = "ao_vivo",
) -> Marco:
    return _marco_de_execucao(
        "video.concluido", f"{run_id}:{instante(concluido_em)}", run_id, canal_id,
        f"{nome_do_formato(snapshot)} concluído", concluido_em, snapshot,
        _detalhe(tema, [_nota_fluxo(snapshot)], formato=_formato_cru(snapshot)),
        estado="ok", ator=ator_da_execucao(snapshot), origem=origem,
    )


def marco_video_falhou(
    run_id: str, canal_id: str, tema: str | None, snapshot: Mapping[str, Any], etapa: str | None,
    codigo: str | None, mensagem: str | None, falhou_em: datetime, *, origem: Origem = "ao_vivo",
) -> Marco:
    formato = nome_do_formato(snapshot)
    titulo = f"{formato} falhou em {_rotulo_etapa(etapa)}" if etapa else f"{formato} falhou"
    return _marco_de_execucao(
        "video.falhou", f"{run_id}:{instante(falhou_em)}", run_id, canal_id, titulo, falhou_em, snapshot,
        _detalhe(tema, [_nota_fluxo(snapshot), _cortar(mensagem, LIMITE_NOTA)], etapa=etapa, codigo=codigo),
        estado="falha", ator=ator_da_execucao(snapshot), origem=origem,
    )


def marco_video_cancelado(
    run_id: str, canal_id: str, tema: str | None, snapshot: Mapping[str, Any], quando: datetime,
    conta_id: str | None = None, *, origem: Origem = "ao_vivo",
) -> Marco:
    return _marco_de_execucao(
        "video.cancelado", run_id, run_id, canal_id,
        f"{nome_do_formato(snapshot)} cancelado por conflito de pauta", quando, snapshot, _detalhe(tema),
        estado="atencao", ator="criador", conta_id=conta_id, origem=origem,
    )


def _plural(n: int, singular: str, plural: str) -> str:
    """Um usa o singular; zero e o resto, o plural."""
    return f"{n} {singular if n == 1 else plural}"


def _nota_mudanca(chave: str, valor: Any) -> str:
    if chave == CHAVE_PALAVRAS:
        return "legenda"
    if chave == CHAVE_CAUDA:
        return "cauda final"
    if chave in ("beats", "imagens"):
        n = len(valor) if isinstance(valor, (list, tuple, set, dict)) else valor
        if isinstance(n, int):
            return _plural(n, "imagem", "imagens")
    return chave.replace("_", " ")


def _ler_data(valor: datetime | str | None) -> datetime | None:
    """Data de dado gravado: ilegível vira None, sem fuso vale UTC."""
    if isinstance(valor, datetime):
        return valor if valor.tzinfo else valor.replace(tzinfo=UTC)
    if isinstance(valor, str) and valor.strip():
        try:
            return ler_instante(valor)
        except ValueError:
            return None
    return None


def marco_video_editado(
    comando_id: str, run_id: str, canal_id: str, tema: str | None, snapshot: Mapping[str, Any],
    mudou: Mapping[str, Any], quando: datetime, conta_id: str | None = None, *, origem: Origem = "ao_vivo",
) -> Marco:
    notas = [_nota_mudanca(chave, valor) for chave, valor in mudou.items()]
    return _marco_de_execucao(
        "video.editado", comando_id, run_id, canal_id, f"{nome_do_formato(snapshot)} editado", quando, snapshot,
        _detalhe(tema, notas, mudou=dict(mudou)), ator="criador", conta_id=conta_id, origem=origem,
    )


def marco_etapa_refeita(
    comando_id: str, run_id: str, canal_id: str, tema: str | None, snapshot: Mapping[str, Any],
    etapa: str, quando: datetime, conta_id: str | None = None, *, origem: Origem = "ao_vivo",
) -> Marco:
    return _marco_de_execucao(
        "etapa.refeita", comando_id, run_id, canal_id, f"Etapa {_rotulo_etapa(etapa)} refeita", quando, snapshot,
        _detalhe(tema, etapa=etapa), ator="criador", conta_id=conta_id, origem=origem,
    )


def marco_publicacao_concluida(
    run_id: str, canal_id: str, video_id: str, titulo_video: str | None, snapshot: Mapping[str, Any],
    publicar_em: datetime | str | None, quando: datetime, fuso: tzinfo, ator: Ator | None = None,
    conta_id: str | None = None, foi_agendada: bool = False, *, origem: Origem = "ao_vivo",
) -> Marco:
    formato = nome_do_formato(snapshot)
    data = _ler_data(publicar_em)
    if data is not None:
        data = data.astimezone(fuso)
        tipo, titulo = "publicacao.agendada", f"{formato} agendado para {data:%d/%m} às {data:%H:%M}"
    elif foi_agendada or publicar_em:
        tipo, titulo = "publicacao.agendada", f"{formato} agendado no YouTube"
    else:
        tipo, titulo = "publicacao.enviada", f"{formato} enviado ao YouTube, privado"
    return _marco_de_execucao(
        tipo, f"{run_id}:{video_id}", run_id, canal_id, titulo, quando, snapshot,
        _detalhe(titulo_video, video_id=video_id, publicar_em=_quando(publicar_em)),
        estado="ok", ator=ator, conta_id=conta_id, origem=origem,
    )


def marco_publicacao_falhou(
    run_id: str, canal_id: str, titulo_video: str | None, snapshot: Mapping[str, Any], codigo: str | None,
    erro: str | None, quando: datetime, ator: Ator | None = None, conta_id: str | None = None,
    *, origem: Origem = "ao_vivo",
) -> Marco:
    return _marco_de_execucao(
        "publicacao.falhou", f"{run_id}:{instante(quando)}", run_id, canal_id, "Envio ao YouTube falhou", quando,
        snapshot, _detalhe(titulo_video, [_cortar(erro, LIMITE_NOTA)], codigo=codigo),
        estado="falha", ator=ator, conta_id=conta_id, origem=origem,
    )


def marco_agendamento_cancelado(
    evento_id: str, run_id: str, canal_id: str, video_id: str | None, titulo_video: str | None,
    publicar_em: datetime | str | None, quando: datetime, conta_id: str | None, *, origem: Origem = "ao_vivo",
) -> Marco:
    return Marco(
        "publicacao.agendamento_cancelado", evento_id, canal_id, "Agendamento cancelado", quando,
        ator="criador", conta_id=conta_id, run_id=run_id,
        detalhe=_detalhe(titulo_video, video_id=video_id, publicar_em=_quando(publicar_em)),
        estado="atencao", origem=origem,
    )


def marco_desempenho_registrado(
    run_id: str, canal_id: str, video_id: str, titulo_video: str | None, janela: int, visualizacoes: int,
    quando: datetime, conta_id: str | None, *, origem: Origem = "ao_vivo",
) -> Marco:
    views = f"{visualizacoes:,}".replace(",", ".")
    return Marco(
        "desempenho.registrado", f"{run_id}:{janela}:{instante(quando)}", canal_id,
        f"Desempenho de {janela} dias registrado", quando, ator="criador", conta_id=conta_id, run_id=run_id,
        detalhe=_detalhe(titulo_video, [f"{views} {'view' if visualizacoes == 1 else 'views'}"], video_id=video_id, janela=janela,
                         visualizacoes=visualizacoes),
        origem=origem,
    )


def marco_lote_shorts(
    lote_id: str, run_id: str, canal_id: str, tema: str | None, propostas: Sequence[Any] | int,
    erro: str | None, quando: datetime, *, origem: Origem = "ao_vivo",
) -> Marco:
    n = propostas if isinstance(propostas, int) else len(propostas)
    if erro is None:
        tipo, estado = "shorts.lote_gerado", "ok"
        titulo = "1 proposta de Short gerada" if n == 1 else f"{n} propostas de Short geradas"
        notas: list[str | None] = []
    else:
        tipo, estado = "shorts.lote_falhou", "falha"
        titulo, notas = "Geração de propostas de Short falhou", [_cortar(erro, LIMITE_NOTA)]
    return Marco(
        tipo, lote_id, canal_id, titulo, quando, ator=None, run_id=run_id,
        detalhe=_detalhe(tema, notas, propostas=n), estado=estado, origem=origem,  # type: ignore[arg-type]
    )


def marco_proposta_short(
    proposta_id: str, aprovada: bool, run_id: str, canal_id: str, gancho: str | None, quando: datetime,
    ator: Ator | None, conta_id: str | None = None, *, origem: Origem = "ao_vivo",
) -> Marco:
    tipo = "shorts.proposta_aprovada" if aprovada else "shorts.proposta_descartada"
    titulo = "Proposta de Short aprovada" if aprovada else "Proposta de Short descartada"
    return Marco(tipo, proposta_id, canal_id, titulo, quando, ator=ator, conta_id=conta_id, run_id=run_id,
                 detalhe=_detalhe(gancho), origem=origem)


def marco_pauta_aprovada(
    aprovacao_id: str, run_id: str, canal_id: str, titulo_pauta: str | None, fluxo_id: str | None,
    quando: datetime, ator: Ator | None, conta_id: str | None = None, sessao_id: str | None = None,
    *, origem: Origem = "ao_vivo",
) -> Marco:
    return Marco("pauta.aprovada", aprovacao_id, canal_id, "Pauta aprovada", quando, ator=ator,
                 conta_id=conta_id, run_id=run_id, sessao_id=sessao_id, fluxo_id=fluxo_id,
                 detalhe=_detalhe(titulo_pauta), origem=origem)


_ESTADO_MENTE = {"ativar": ("mente.ativada", "Mente ativada"), "pausar": ("mente.pausada", "Mente pausada"),
                 "retomar": ("mente.retomada", "Mente retomada")}


def marco_mente_estado(
    evento_id: str, acao: str, canal_id: str, conta_id: str | None, quando: datetime,
    *, origem: Origem = "ao_vivo",
) -> Marco:
    if acao not in _ESTADO_MENTE:
        raise ValueError(f"ação da Mente desconhecida: {acao!r}")
    tipo, titulo = _ESTADO_MENTE[acao]
    return Marco(tipo, evento_id, canal_id, titulo, quando, ator="criador", conta_id=conta_id,
                 detalhe=_detalhe(None), origem=origem)


_SESSAO_POR_ESTADO = {
    "concluida": ("mente.sessao_concluida", "concluído", "ok"),
    "falhou": ("mente.sessao_falhou", "falhou", "falha"),
    "orcamento_esgotado": ("mente.orcamento_esgotado", "parou: orçamento esgotado", "atencao"),
}


def marco_sessao_mente(
    sessao_id: str, canal_id: str, tipo: str, estado: str, conta_id: str | None, ferramentas: int | None,
    custo_usd: float | None, iniciada_em: datetime, terminada_em: datetime | None, erro_codigo: str | None,
    erro: str | None, *, origem: Origem = "ao_vivo",
) -> Marco | None:
    if tipo == "conversa" or estado not in _SESSAO_POR_ESTADO:
        return None
    tipo_marco, sufixo, estado_marco = _SESSAO_POR_ESTADO[estado]
    notas: list[str | None] = []
    if ferramentas is not None:
        notas.append(f"{ferramentas} {'ferramenta usada' if ferramentas == 1 else 'ferramentas usadas'}")
    if custo_usd is not None:
        notas.append(f"US$ {custo_usd:.2f}".replace(".", ","))
    try:
        duracao = (terminada_em - iniciada_em).total_seconds()  # type: ignore[operator]
    except (TypeError, AttributeError):
        duracao = None  # falta uma das datas ou uma é ingênua: sem nota de duração
    if duracao is not None and duracao >= 0:
        notas.append(duracao_curta(duracao))
    rotulo = ROTULO_SESSAO.get(tipo, tipo)
    return Marco(
        tipo_marco, sessao_id, canal_id, f"{rotulo} {sufixo}", _ler_data(terminada_em) or _ler_data(iniciada_em) or datetime.now(UTC), ator="mente",
        conta_id=conta_id, sessao_id=sessao_id,
        detalhe=_detalhe(_cortar(erro, LIMITE_NOTA), notas, tipo=tipo, erro_codigo=erro_codigo),
        estado=estado_marco, origem=origem,  # type: ignore[arg-type]
    )


_TITULO_DECISAO_CRIADA = {
    "video": "Vídeo aguarda aprovação para publicar",
    "promocao": "Promoção de fluxo proposta",
    "run_reprovada": "Aviso de vídeo reprovado",
}
_TITULO_DECISAO_RESOLVIDA = {
    ("video", "aprovada"): "Vídeo aprovado para publicação",
    ("video", "recusada"): "Vídeo recusado para publicação",
    ("promocao", "aprovada"): "Promoção de fluxo aprovada",
    ("promocao", "recusada"): "Promoção de fluxo recusada",
    ("run_reprovada", "dispensada"): "Aviso de vídeo reprovado dispensado",
}
_RESULTADOS_DECISAO = {"aprovada": "aprovada", "recusada": "recusada", "dispensada": "dispensada"}


def marco_decisao_criada(
    decisao_id: str, canal_id: str, tipo_decisao: str, titulo_decisao: str | None, quando: datetime,
    run_id: str | None = None, fluxo_id: str | None = None, versao: str | None = None,
    sessao_id: str | None = None, *, origem: Origem = "ao_vivo",
) -> Marco:
    return Marco(
        "decisao.criada", decisao_id, canal_id, _TITULO_DECISAO_CRIADA.get(tipo_decisao, "Decisão registrada"), quando,
        ator="mente" if tipo_decisao == "promocao" else "sistema", run_id=run_id, sessao_id=sessao_id,
        fluxo_id=fluxo_id, versao=versao, detalhe=_detalhe(titulo_decisao, tipo_decisao=tipo_decisao),
        estado="atencao", origem=origem,
    )


def marco_decisao_resolvida(
    decisao_id: str, canal_id: str, tipo_decisao: str, resultado: str, titulo_decisao: str | None,
    motivo: str | None, conta_id: str | None, quando: datetime, run_id: str | None = None,
    fluxo_id: str | None = None, versao: str | None = None, *, origem: Origem = "ao_vivo",
) -> Marco:
    if resultado not in _RESULTADOS_DECISAO:
        raise ValueError(f"resultado de decisão desconhecido: {resultado!r}")
    titulo = _TITULO_DECISAO_RESOLVIDA.get((tipo_decisao, resultado), f"Decisão {_RESULTADOS_DECISAO[resultado]}")
    return Marco(
        f"decisao.{resultado}", decisao_id, canal_id, titulo,
        quando, ator="criador", conta_id=conta_id, run_id=run_id, fluxo_id=fluxo_id, versao=versao,
        detalhe=_detalhe(titulo_decisao, [_cortar(motivo, LIMITE_NOTA)], tipo_decisao=tipo_decisao),
        origem=origem,
    )


def marco_fluxo_criado(
    canal_id: str, fluxo_id: str, versao: str | None, nome: str | None, quando: datetime, ator: Ator | None,
    conta_id: str | None = None, sessao_id: str | None = None, *, origem: Origem = "ao_vivo",
) -> Marco:
    return Marco("fluxo.criado", f"{canal_id}:{fluxo_id}", canal_id, "Fluxo criado", quando, ator=ator,
                 conta_id=conta_id, sessao_id=sessao_id, fluxo_id=fluxo_id, versao=versao,
                 detalhe=_detalhe(nome), origem=origem)


def marco_fluxo_decidido(
    evento_id: str, canal_id: str, fluxo_id: str, versao: str | None, nome: str | None, aprovado: bool,
    motivo: str | None, conta_id: str | None, quando: datetime, *, origem: Origem = "ao_vivo",
) -> Marco:
    return Marco(
        "fluxo.aprovado" if aprovado else "fluxo.rebaixado", evento_id, canal_id,
        "Fluxo aprovado" if aprovado else "Fluxo rebaixado", quando, ator="criador", conta_id=conta_id,
        fluxo_id=fluxo_id, versao=versao,
        detalhe=_detalhe(nome or fluxo_id, [_cortar(motivo, LIMITE_NOTA)]),
        estado="ok" if aprovado else "atencao", origem=origem,
    )


_TITULO_REFERENCIA = {
    "adicionada": "Canal de referência adicionado",
    "aceita": "Canal de referência aceito",
    "descartada": "Canal de referência descartado",
    "removida": "Canal de referência removido",
}


def marco_referencia(
    evento_id: str, acao: str, canal_id: str, ref_canal_id: str, titulo_ref: str | None,
    conta_id: str | None, quando: datetime, *, origem: Origem = "ao_vivo",
) -> Marco:
    if acao not in _TITULO_REFERENCIA:
        raise ValueError(f"ação sobre referência desconhecida: {acao!r}")
    return Marco(f"referencia.{acao}", evento_id, canal_id, _TITULO_REFERENCIA[acao], quando, ator="criador",
                 conta_id=conta_id, detalhe=_detalhe(titulo_ref or ref_canal_id, ref_canal_id=ref_canal_id),
                 origem=origem)


def marco_licao(
    licao_id: str, canal_id: str, sessao_id: str | None, regra: str | None, confianca: str | None,
    amostra: int | None, quando: datetime, *, origem: Origem = "ao_vivo",
) -> Marco:
    notas = [f"confiança {confianca}" if confianca else None, _plural(amostra, "vídeo", "vídeos") if amostra is not None else None]
    return Marco("licao.registrada", licao_id, canal_id, "Lição registrada", quando, ator="mente",
                 sessao_id=sessao_id, detalhe=_detalhe(regra, notas, confianca=confianca, amostra=amostra),
                 origem=origem)
