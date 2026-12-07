"""Sessões da Mente do canal: preparo de ciclo e conversa, e a execução que sempre fecha.

`preparar_*` roda no caminho da requisição (ou do agendador) e só põe a sessão
na fila do canal: as recusas (`MenteInativa`, `MentePausada`, e `MenteOcupada`
para a conversa que ainda está rodando) chegam a quem pediu. `executar_sessao`
roda depois, pelo dreno da fila (`services/mente_canal_fila.py`): promove a
sessão quando é a vez dela e nunca levanta; todo desfecho, até uma exceção
inesperada, vira o estado final gravado da sessão.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from zoneinfo import ZoneInfo

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

from forge.agents.mente_canal import executar_loop
from forge.domain.configuracao_modelos import aplicar_sessao_mente
from forge.domain.mente_canal import (
    EstadoMente,
    EstadoSessao,
    TipoSessao,
    Uso,
    preco_usd_por_mtok,
)
from forge.infrastructure.logging import get_logger
from forge.llms.mente_canal import build_mente_canal_model
from forge.prompts.loader import load_prompt
from forge.repositories.mente_canal import MenteRepository
from forge.repositories.mente_canal_estudos import EstudosRepository
from forge.repositories.mente_canal_experimentos import ExperimentosRepository
from forge.repositories.demanda import DemandaRepository
from forge.services.demanda import DemandaService
from forge.services.mente_canal_coleta import coletor_real
from forge.services.mente_canal_coleta_aberta import coletor_aberto_real
from forge.services.mente_canal_estudos import EstudosMente
from forge.services.mente_canal_execucao import LimitesOrcamento, Orcamento
from forge.services.mente_canal_experimentos import ExperimentosMente
from forge.services.mente_canal_plano import ExecutoresMente, PlanoMente
from forge.services.mente_canal_ferramentas import (
    LeitoresMente,
    leitores_reais,
    montar_ferramentas,
)

log = get_logger(__name__)

TIPOS_COM_VIDEO_DO_DIA = frozenset({"ciclo_diario", "ciclo_semanal"})

PROMPT_CICLO: dict[str, str] = {
    "ciclo_diario": "mente_canal_ciclo_diario",
    "ciclo_manual": "mente_canal_ciclo_manual",
    "ciclo_semanal": "mente_canal_ciclo_semanal",
    "pedido_video": "mente_canal_pedido_video",
}

# Primeira mensagem do criador numa sessão `pedido_video`; o tema volta ao contexto a partir dela.
PEDIDO_COM_TEMA = "Pedido de vídeo: "
PEDIDO_TEMA_LIVRE = "Pedido de vídeo, tema livre"


class MenteInativa(Exception):
    """A Mente não foi ativada para este canal."""


class MentePausada(Exception):
    """A Mente está pausada: ciclos não rodam até ser retomada."""


def _exigir_ativa(repo: MenteRepository, canal: str) -> EstadoMente:
    estado = repo.estado(canal)
    if estado is None or not estado.ativa:
        raise MenteInativa(canal)
    return estado


def _modelo_com_preco(settings) -> tuple[str, str, tuple[float, float]]:
    """Provider, modelo e preço da Mente, recusados se não houver preço: sem ele o teto de custo não vale."""
    modelo = settings.resolved_mente_canal_model
    preco = preco_usd_por_mtok(modelo, settings.mente_canal_preco_usd_mtok)
    if preco is None:
        raise ValueError(
            f"Sem preço conhecido para o modelo da Mente '{modelo}': defina "
            "FORGE_MENTE_CANAL_PRECO_ENTRADA_USD_MTOK e "
            "FORGE_MENTE_CANAL_PRECO_SAIDA_USD_MTOK (US$ por milhão de tokens) "
            "para que o teto de custo valha."
        )
    return settings.mente_canal_provider, modelo, preco


def _abrir(
    repo: MenteRepository, settings, canal, tipo, conta, *,
    agora: datetime | None = None, mensagem: str | None = None,
) -> str:
    """Enfileira a sessão com o modelo e o preço de agora, presos a ela desde a entrada."""
    provider, modelo, preco = _modelo_com_preco(settings)
    sessao_id, _ = repo.enfileirar_sessao(
        canal, tipo, conta, modelo, provider=provider, preco=preco, agora=agora, mensagem=mensagem,
    )
    return sessao_id


def preparar_ciclo(
    repo: MenteRepository,
    settings,
    canal: str,
    tipo: Literal["ciclo_diario", "ciclo_manual", "ciclo_semanal"],
    conta: str | None,
    agora: datetime | None = None,
) -> str:
    estado = _exigir_ativa(repo, canal)
    if estado.pausada:
        raise MentePausada(canal)
    return _abrir(repo, settings, canal, tipo, conta, agora=agora)


def preparar_pedido_video(
    repo: MenteRepository, settings, canal: str, conta: str, tema: str | None,
    agora: datetime | None = None,
) -> str:
    """Enfileira a sessão em que a Mente gera um vídeo a pedido do criador, com `tema` ou sem ele."""
    estado = _exigir_ativa(repo, canal)
    if estado.pausada:
        raise MentePausada(canal)
    tema = (tema or "").strip()
    return _abrir(
        repo, settings, canal, "pedido_video", conta, agora=agora,
        mensagem=PEDIDO_COM_TEMA + tema if tema else PEDIDO_TEMA_LIVRE,
    )


def _tema_do_pedido(repo: MenteRepository, sessao_id: str) -> str | None:
    for m in repo.mensagens(sessao_id):
        if m["papel"] == "criador" and m["texto"].startswith(PEDIDO_COM_TEMA):
            return m["texto"][len(PEDIDO_COM_TEMA):]
        if m["papel"] == "criador":
            return None
    return None


def preparar_conversa(
    repo: MenteRepository,
    settings,
    canal: str,
    conta: str,
    pergunta: str,
    sessao_id: str | None,
    agora: datetime | None = None,
) -> str:
    # Conversa com a Mente pausada é permitida: só não grava nota.
    _exigir_ativa(repo, canal)
    if sessao_id is None:
        return _abrir(repo, settings, canal, "conversa", conta, agora=agora, mensagem=pergunta)
    # A sessão guarda o próprio modelo e preço: o de agora não a afeta.
    repo.reabrir_conversa(canal, sessao_id, agora=agora, mensagem=pergunta)
    return sessao_id


@dataclass(frozen=True)
class _Desfecho:
    estado: EstadoSessao
    erro_codigo: str | None = None
    erro: str | None = None


@dataclass
class _Execucao:
    """O que a execução já sabe quando precisa fechar a sessão, inclusive no erro."""

    tipo: TipoSessao | None = None
    orcamento: Orcamento | None = None


def _historico(repo: MenteRepository, sessao_id: str) -> list[BaseMessage]:
    saida: list[BaseMessage] = []
    for m in repo.mensagens(sessao_id):
        if m["papel"] == "criador":
            saida.append(HumanMessage(m["texto"]))
        elif m["papel"] == "mente":
            saida.append(AIMessage(m["texto"]))
    return saida


def _sistema(repo: MenteRepository, canal: str, dono: str) -> SystemMessage:
    """Prompt de sistema com o canal no fim, como dado (o título vem do YouTube)."""
    dados = {"canal_id": canal, "titulo": repo.titulo_canal(canal, dono) or canal}
    return SystemMessage(
        load_prompt("mente_canal_sistema").rstrip()
        + "\n\n## Este canal\n\n"
        + json.dumps(dados, ensure_ascii=False)
    )


def _resumo_experimentos(experimentos: ExperimentosMente | None) -> list[dict]:
    """Versões atuais ou com run, no mesmo formato enxuto da ferramenta `placar_experimentos`."""
    if experimentos is None:
        return []
    return [v for v in experimentos.placar_compacto() if v["atual"] or v["runs"]]


def _montar_estudos(
    db, settings, estudos_repo: EstudosRepository, leitores: LeitoresMente, canal: str,
    sessao_id: str, orcamento: Orcamento, agora: Callable[[], datetime],
) -> EstudosMente:
    """Estudos da sessão; com a coleta aberta ligada, o coletor aberto é um só por sessão."""
    aberto = demanda = None
    no_catalogo: Callable[[str], bool] = lambda _: False  # noqa: E731
    if settings.mente_canal_coleta_aberta:
        try:
            aberto = coletor_aberto_real(settings)
            demanda = DemandaService(
                DemandaRepository(db), aberto, settings, agora=agora,
                ao_chamar=lambda operacao: estudos_repo.registrar_cota(
                    canal, sessao_id, operacao, 0, quando=agora()),
            )
            formatos = ExperimentosRepository(db)
            # Leitura local: todo vídeo do catálogo com formato lido (os de execução também); nada de rede.
            no_catalogo = lambda video_id: video_id in formatos.formatos(canal)  # noqa: E731
        except Exception as e:  # noqa: BLE001 - sem coletor aberto, a sessão segue sem as ferramentas abertas
            log.warning("mente_canal_coleta_aberta_indisponivel", canal=canal, sessao_id=sessao_id,
                        tipo_erro=type(e).__name__)
            aberto = demanda = None
            no_catalogo = lambda _: False  # noqa: E731
    return EstudosMente(
        estudos_repo, coletor_real(leitores.youtube()), canal,
        sessao_id=sessao_id, orcamento=orcamento, settings=settings, agora=agora,
        aberto=aberto, demanda=demanda, no_catalogo=no_catalogo,
    )


def _ligar_demanda_ao_plano(
    plano: PlanoMente, estudos: EstudosMente | None, repo: MenteRepository, canal: str,
) -> None:
    """`verificar_tema` usa a demanda da sessão e respeita a pausa no momento da chamada.

    O serviço é o dos estudos (o de `_montar_estudos`): cada ida à rede fica em
    `mente_canal_cota` e o teto de chamadas abertas é um só por sessão. A ferramenta
    continua de leitura para a regra da pausa, mas a parte de demanda é pulada com a
    Mente pausada: ela vai à rede.
    """
    servico = getattr(estudos, "demanda", None)
    base = servico.pesquisar if servico is not None else plano.executores.pesquisar_demanda
    if base is None:
        return

    def pesquisar(termo: str) -> dict | None:
        atual = repo.estado(canal)
        if atual is not None and atual.pausada:
            log.info("mente_canal_demanda_pulada_pausa", canal=canal)
            return None
        return base(termo)

    plano.usar_demanda(pesquisar)


def _contexto_da_coleta_aberta(estudos: EstudosMente | None, agora: datetime) -> dict:
    """Linha de contexto só quando o coletor aberto está bloqueado; falha vira log."""
    aberto = getattr(estudos, "aberto", None)
    if aberto is None:
        return {}
    try:
        ate = aberto.estado().get("bloqueado_ate")
        if ate and datetime.fromisoformat(ate) > agora:
            return {"coleta_aberta": f"bloqueada até {ate}"}
    except Exception as e:  # noqa: BLE001 - o contexto nunca derruba a sessão
        log.warning("mente_canal_contexto_coleta_falhou", tipo_erro=type(e).__name__)
    return {}


def _contexto_do_plano(plano: PlanoMente | None) -> dict:
    """Fila, recusas e uso da semana; qualquer falha vira log e o ciclo segue sem esse bloco."""
    if plano is None:
        return {}
    try:
        pendentes = [
            {k: d.get(k) for k in ("id", "tipo", "titulo", "run_id", "fluxo_id", "versao")}
            for d in plano.decisoes("pendente", 50)
        ]
        return {
            "decisoes_pendentes": pendentes,
            "recusas_recentes": plano.recusas_recentes(10),
            "uso_semana": plano.uso_semana(),
        }
    except Exception as e:  # noqa: BLE001 - o contexto do plano nunca derruba a sessão
        log.warning("mente_canal_contexto_plano_falhou", canal=plano.canal, tipo_erro=type(e).__name__)
        return {}


def _mensagens(
    repo: MenteRepository,
    estudos_repo: EstudosRepository,
    canal: str,
    dono: str,
    sessao_id: str,
    tipo: TipoSessao,
    hoje,
    experimentos: ExperimentosMente | None = None,
    plano: PlanoMente | None = None,
    estudos: EstudosMente | None = None,
    agora: datetime | None = None,
) -> list[BaseMessage]:
    sistema = _sistema(repo, canal, dono)
    if tipo == "conversa":
        return [sistema, *_historico(repo, sessao_id)]
    contexto = {
        "hoje": hoje.isoformat(),
        "notas": repo.notas(canal),
        "ultimo_relatorio": repo.ultimo_relatorio(canal),
        "licoes": estudos_repo.licoes(canal, 20),
        "referencias": estudos_repo.referencias(canal, "lista"),
        "experimentos": _resumo_experimentos(experimentos),
        "rebaixamentos_recentes": ExperimentosRepository(estudos_repo.db).rebaixamentos(canal, 10),
        **_contexto_do_plano(plano),
        **_contexto_da_coleta_aberta(estudos, agora or datetime.now(UTC)),
    }
    if tipo == "pedido_video":
        # O tema é do criador (o pedido dele), não texto de terceiros.
        contexto["pedido"] = {"tema": _tema_do_pedido(repo, sessao_id)}
    texto = load_prompt(PROMPT_CICLO[tipo]) + "\n\n" + json.dumps(
        contexto, ensure_ascii=False, default=str
    )
    return [sistema, HumanMessage(texto)]


CAUSAS_DA_FALTA_DE_VIDEO = frozenset({
    "acervo_indisponivel", "tema_nao_verificado", "eixo_repetido", "autor_repetido", "tema_parecido",
    "familia_repetida", "limite_julgamentos", "limite_verificacoes",
})
# Recusas e travas do rodízio e da novidade: a causa de fundo quando a execução bate num limite.
_CAUSAS_DE_VARIEDADE = frozenset({"eixo_repetido", "autor_repetido", "tema_parecido", "familia_repetida"})
_LIMITES_DA_EXECUCAO = frozenset({"limite_verificacoes", "limite_julgamentos"})


def _codigo_do_passo(passo: dict) -> str | None:
    """Recusa de regra do passo, ou a trava de um `verificar_tema` sustentado mas não liberado."""
    saida = passo["saida"] if isinstance(passo["saida"], dict) else {}
    if passo["estado"] == "recusado":
        codigo = saida.get("recusado")
        return codigo if codigo in CAUSAS_DA_FALTA_DE_VIDEO else None
    if passo["estado"] == "ok" and passo["ferramenta"] == "verificar_tema":
        variedade = saida.get("variedade")
        trava = variedade.get("trava") if isinstance(variedade, dict) else None
        return trava if trava in _CAUSAS_DE_VARIEDADE else None
    return None


def _causa_da_falta_de_video(repo: MenteRepository, canal: str, sessao_id: str) -> str:
    """Por que o vídeo do dia não saiu, quando o último passo de verificar ou gerar foi barrado por regra.

    Barrado é recusado ou, num `verificar_tema` sustentado, travado pelo rodízio. Quando o último é um
    limite da execução, diz também a última recusa de variedade que veio antes dele.
    """
    sessao = repo.sessao(canal, sessao_id) or {}
    passos = [p for p in sessao.get("passos", []) if p["ferramenta"] in ("verificar_tema", "gerar_video")]
    if not passos:
        return ""
    ultimo = passos[-1]
    codigo = _codigo_do_passo(ultimo)
    if codigo is None:
        return ""
    if codigo in _LIMITES_DA_EXECUCAO:
        anterior = next((c for c in map(_codigo_do_passo, reversed(passos[:-1])) if c in _CAUSAS_DE_VARIEDADE),
                        None)
        if anterior is not None:
            codigo = f"{codigo} depois de {anterior}"
    como = "recusado" if ultimo["estado"] == "recusado" else "travado pelo rodízio"
    return f" Último passo ({ultimo['ferramenta']}) {como}: {codigo}."


def _executar(
    db,
    settings,
    repo: MenteRepository,
    canal: str,
    sessao_id: str,
    execucao: _Execucao,
    *,
    modelo: BaseChatModel | None,
    leitores: LeitoresMente | None,
    estudos: EstudosMente | None,
    agora: Callable[[], datetime],
    executores: ExecutoresMente | None = None,
    workflow_version: int = 1,
    git_commit: str = "scaffold",
) -> _Desfecho:
    estado = repo.estado(canal)
    sessao = repo.sessao_resumo(canal, sessao_id)
    if sessao is None:
        raise KeyError(sessao_id)
    tipo: TipoSessao = sessao["tipo"]
    execucao.tipo = tipo
    if estado is None or not estado.ativa:
        return _Desfecho("falhou", "inativa")

    # A sessão fica presa ao modelo e preço do preparo: tudo daqui em diante usa estas settings.
    preco_sessao = (
        (sessao["preco_entrada_usd_mtok"], sessao["preco_saida_usd_mtok"])
        if sessao["preco_entrada_usd_mtok"] is not None and sessao["preco_saida_usd_mtok"] is not None
        else None
    )
    settings = aplicar_sessao_mente(settings, sessao["provider"], sessao["modelo"], preco_sessao)

    fuso = ZoneInfo(settings.mente_canal_fuso)
    hoje = agora().astimezone(fuso).date()
    limites = LimitesOrcamento(
        max_ferramentas=settings.mente_canal_max_ferramentas,
        max_tokens=settings.mente_canal_max_tokens,
        max_custo_usd=settings.mente_canal_max_custo_ciclo_usd,
        custo_dia_restante_usd=(
            settings.mente_canal_max_custo_dia_usd - repo.custo_do_dia(canal, hoje, fuso)
        ),
        max_cota=settings.mente_canal_max_cota_ciclo,
    )
    orcamento = Orcamento(limites, sessao["modelo"], settings.mente_canal_preco_usd_mtok)
    execucao.orcamento = orcamento
    if limites.custo_dia_restante_usd <= 0:
        return _Desfecho("orcamento_esgotado", "custo_dia")

    # Sem linha em acesso_canais para o dono, o contexto do canal levanta KeyError.
    try:
        leitores = leitores or leitores_reais(db, settings, canal, estado.dono)
        conexao = leitores.conexao()
    except KeyError as e:
        return _Desfecho("falhou", "sem_acesso", str(e))
    if conexao != "ok":
        return _Desfecho("falhou", conexao)

    if modelo is None:
        try:
            modelo = build_mente_canal_model(settings)
        except Exception as e:  # noqa: BLE001 - chave ausente ou provider mal configurado
            return _Desfecho("falhou", "configuracao", str(e))

    estudos_repo = EstudosRepository(db)
    if estudos is None and leitores.youtube is not None:
        # Mesmo ContextoCanal dos leitores: a cota gasta conta no orçamento desta sessão.
        estudos = _montar_estudos(
            db, settings, estudos_repo, leitores, canal, sessao_id, orcamento, agora
        )
    experimentos = ExperimentosMente(
        db, settings, canal, sessao_id=sessao_id, orcamento=orcamento, agora=agora
    )
    plano = PlanoMente(
        db, settings, canal, dono=estado.dono, sessao_id=sessao_id, executores=executores,
        workflow_version=workflow_version, git_commit=git_commit, agora=agora,
        pedido=tipo == "pedido_video",
    )
    _ligar_demanda_ao_plano(plano, estudos, repo, canal)
    try:
        plano.sincronizar_decisoes()
    except Exception as e:  # noqa: BLE001 - a fila é do criador; sem ela a sessão segue
        log.warning(
            "mente_canal_sincronizacao_falhou", canal=canal, sessao_id=sessao_id,
            tipo_erro=type(e).__name__,
        )
    ferramentas = montar_ferramentas(
        leitores, repo, canal, sessao_id, tipo=tipo, pausada=estado.pausada,
        estudos=estudos, experimentos=experimentos, plano=plano,
        fuso=fuso,
    )

    def pausada() -> bool:
        atual = repo.estado(canal)
        return bool(atual and atual.pausada) and tipo != "conversa"

    def sessao_viva() -> bool:
        atual = repo.sessao_resumo(canal, sessao_id)
        return atual is not None and atual["estado"] == "em_andamento"

    resultado = executar_loop(
        modelo,
        ferramentas,
        _mensagens(repo, estudos_repo, canal, estado.dono, sessao_id, tipo, hoje, experimentos, plano,
                   estudos, agora()),
        repo=repo,
        sessao_id=sessao_id,
        orcamento=orcamento,
        pausada=pausada,
        sessao_viva=sessao_viva,
    )
    # Só os ciclos prestam contas por relatório; conversa e pedido terminam com uma mensagem.
    if resultado.estado == "concluida" and tipo.startswith("ciclo_"):
        relatorio = repo.ultimo_relatorio(canal)
        if relatorio is None or relatorio["sessao_id"] != sessao_id:
            return _Desfecho("falhou", "sem_relatorio")
        # Um vídeo longo por dia é obrigatório no ciclo agendado (o semanal toma o
        # lugar do diário no domingo); o manual é extra e não cobra a meta.
        if tipo in TIPOS_COM_VIDEO_DO_DIA and plano.video_do_dia_pendente():
            return _Desfecho(
                "falhou", "sem_video_do_dia",
                "O ciclo terminou sem gerar o vídeo longo do dia."
                + _causa_da_falta_de_video(repo, canal, sessao_id),
            )
    return _Desfecho(resultado.estado, resultado.erro_codigo, resultado.erro)


def executar_sessao(
    db,
    settings,
    canal: str,
    sessao_id: str,
    *,
    modelo: BaseChatModel | None = None,
    leitores: LeitoresMente | None = None,
    estudos: EstudosMente | None = None,
    agora: Callable[[], datetime] | None = None,
    executores: ExecutoresMente | None = None,
    workflow_version: int = 1,
    git_commit: str = "scaffold",
) -> None:
    """Roda a sessão enfileirada por `preparar_*` e sempre a fecha; nunca levanta.

    Sessão `na_fila` é promovida antes, com o `agora` recebido; se não é a vez
    dela (`aguarda`) ou ela venceu na fila (`expirada`), volta sem chamar o
    modelo. Fora isso só roda uma sessão `em_andamento` deste canal. Outra (já
    fechada, varrida como órfã, de outro canal, inexistente) é recusada sem
    chamar o modelo e sem fechar nada: o estado dela não é desta execução.
    """
    relogio = agora or (lambda: datetime.now(UTC))
    try:
        repo = MenteRepository(db)
        atual = repo.sessao_resumo(canal, sessao_id)
        if atual is not None and atual["estado"] == "na_fila":
            # Um relógio só: o dia que expira e o início gravado vêm do mesmo instante.
            instante = relogio()
            fuso = ZoneInfo(settings.mente_canal_fuso)
            inicio = repo.iniciar_sessao(
                canal, sessao_id, hoje=instante.astimezone(fuso).date(), fuso=fuso, agora=instante,
            )
            if inicio != "iniciada":
                if inicio == "aguarda":
                    log.info("mente_canal_sessao_aguarda_fila", canal=canal, sessao_id=sessao_id)
                else:  # expirada na fila, ou já não está nela
                    log.info("mente_canal_sessao_nao_iniciada", canal=canal, sessao_id=sessao_id, inicio=inicio)
                return
            atual = repo.sessao_resumo(canal, sessao_id)
    except Exception:  # noqa: BLE001 - nunca levanta
        log.exception("mente_canal_sessao_ilegivel", canal=canal, sessao_id=sessao_id)
        return
    if atual is None or atual["estado"] != "em_andamento":
        log.warning(
            "mente_canal_sessao_recusada",
            canal=canal,
            sessao_id=sessao_id,
            estado=atual["estado"] if atual else None,
        )
        return
    execucao = _Execucao()
    try:
        repo = MenteRepository(db)
        desfecho = _executar(
            db, settings, repo, canal, sessao_id, execucao,
            modelo=modelo, leitores=leitores, estudos=estudos,
            agora=relogio,
            executores=executores, workflow_version=workflow_version, git_commit=git_commit,
        )
    except Exception as e:  # noqa: BLE001 - a sessão nunca fica em andamento
        log.exception(
            "mente_canal_sessao_erro_interno",
            canal=canal,
            sessao_id=sessao_id,
            tipo_erro=type(e).__name__,
        )
        desfecho = _Desfecho("falhou", "erro_interno", f"{type(e).__name__}: {e}")

    # Só o uso desta execução: `fechar_sessao` soma ao que a sessão já tinha.
    uso = execucao.orcamento.uso if execucao.orcamento is not None else Uso()
    try:
        fechou = MenteRepository(db).fechar_sessao(
            sessao_id, desfecho.estado, uso, desfecho.erro_codigo, desfecho.erro
        )
    except Exception:  # noqa: BLE001 - nunca levanta; a subida da API libera a órfã
        log.exception("mente_canal_fechar_falhou", canal=canal, sessao_id=sessao_id)
        return
    if not fechou:  # fechada por fora no meio da execução; o repositório já registrou
        return
    log.info(
        "mente_canal_sessao_fechada",
        canal=canal,
        sessao_id=sessao_id,
        tipo=execucao.tipo,
        estado=desfecho.estado,
        erro_codigo=desfecho.erro_codigo,
        tokens_entrada=uso.tokens_entrada,
        tokens_saida=uso.tokens_saida,
        custo_usd=uso.custo_usd,
    )
