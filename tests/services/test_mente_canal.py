from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from agents.modelo_roteirizado import ModeloRoteirizado
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from forge.domain.mente_canal import Uso
from forge.infrastructure.config import Settings
from forge.prompts.loader import load_prompt
from forge.repositories.mente_canal import MenteRepository
from forge.services.mente_canal import (
    MenteInativa,
    MentePausada,
    executar_sessao,
    preparar_agente,
    preparar_conversa,
)
from forge.repositories.mente_canal_estudos import EstudosRepository
from forge.repositories.mente_canal_indicacoes import IndicacoesRepository
from forge.services.mente_canal_coleta import Coleta, ResultadoTranscricao
from forge.services.mente_canal_estudos import EstudosMente
from forge.services.mente_canal_ferramentas import LeitoresMente

CANAL = "UC1"
DONO = "pessoa"
SP = ZoneInfo("America/Sao_Paulo")


def _hoje():
    return datetime.now(UTC).astimezone(SP).date()

RELATORIO = {
    "resumo": "O canal cresceu.",
    "achados": [{"titulo": "A", "evidencia": "e", "confianca": "alta", "amostra": 1}],
}


@pytest.fixture
def repo(db):
    return MenteRepository(db)


@pytest.fixture
def settings():
    # Sem meta diária: os testes do vídeo do dia ligam a meta explicitamente.
    return Settings(_env_file=None, anthropic_api_key="k-teste", mente_canal_videos_por_dia=0)


@pytest.fixture
def ativa(repo):
    return repo.ativar(CANAL, DONO)


def _leitores(**sobrescritas) -> LeitoresMente:
    padrao = dict(
        conexao=lambda: "ok",
        resumo_canal=lambda inicio, fim: {"views": 10},
        listar_videos=lambda ordem, limite: {"videos": []},
        detalhe_video=lambda video_id, inicio, fim: {"video": {"video_id": video_id}},
        listar_execucoes=lambda limite: [],
        publicacoes=lambda: [],
        fluxos=lambda: [],
        board=lambda: {"posicionamento": "", "pauta": None, "ideias": [], "aprovacoes": []},
    )
    padrao.update(sobrescritas)
    return LeitoresMente(**padrao)


def _chamada(nome, args=None, cid="c1"):
    return {"name": nome, "args": args or {}, "id": cid, "type": "tool_call"}


def _uso(entrada, saida):
    return {"input_tokens": entrada, "output_tokens": saida, "total_tokens": entrada + saida}


def _linha(repo, sid):
    return repo.sessao(CANAL, sid)


def _iniciar(repo, sid):
    """Promove a sessão da fila, como `executar_sessao` faria antes de rodar."""
    return repo.iniciar_sessao(CANAL, sid, hoje=_hoje(), fuso=SP, agora=datetime.now(UTC))


def test_preparar_agente_enfileira_com_o_agora_recebido(repo, settings):
    with pytest.raises(MenteInativa):
        preparar_agente(repo, settings, CANAL, "analista", DONO)
    repo.ativar(CANAL, DONO)
    repo.pausar(CANAL, DONO)
    with pytest.raises(MentePausada):
        preparar_agente(repo, settings, CANAL, "analista", DONO)
    repo.retomar(CANAL, DONO)
    # O relógio de hoje: um instante fixo faria a promoção abaixo depender da data do teste.
    agora = datetime.now(UTC)
    sid = preparar_agente(repo, settings, CANAL, "produtor", None, agora=agora)
    linha = _linha(repo, sid)
    assert linha["estado"] == "na_fila"
    assert linha["enfileirada_em"] == agora.isoformat(timespec="microseconds")
    assert linha["tipo"] == "produtor"
    assert linha["modelo"] == "claude-sonnet-5-5"
    # Outra sessão já em andamento não recusa mais: a nova entra na fila atrás.
    assert _iniciar(repo, sid) == "iniciada"
    outra = preparar_agente(repo, settings, CANAL, "analista", DONO)
    assert repo.lugar_na_fila(CANAL, outra)["estado"] == "na_fila"


def test_conversa_permitida_com_mente_pausada(repo, settings):
    with pytest.raises(MenteInativa):
        preparar_conversa(repo, settings, CANAL, DONO, "Oi?", None)
    repo.ativar(CANAL, DONO)
    repo.pausar(CANAL, DONO)
    sid = preparar_conversa(repo, settings, CANAL, DONO, "Como vai o canal?", None)
    linha = _linha(repo, sid)
    assert linha["tipo"] == "conversa"
    assert linha["conta_id"] == DONO
    assert [(m["papel"], m["texto"]) for m in linha["mensagens"]] == [
        ("criador", "Como vai o canal?")
    ]


def test_analista_completo_grava_relatorio_e_fecha_concluida(db, repo, settings, ativa):
    sid = preparar_agente(repo, settings, CANAL, "analista", DONO)
    repo.gravar_nota(CANAL, sid, "nota antiga")
    modelo = ModeloRoteirizado(respostas=[
        AIMessage(content="", tool_calls=[_chamada("resumo_canal")], usage_metadata=_uso(1000, 100)),
        AIMessage(
            content="",
            tool_calls=[_chamada("emitir_relatorio", RELATORIO, "c2")],
            usage_metadata=_uso(2000, 200),
        ),
        AIMessage(content="feito", usage_metadata=_uso(3000, 300)),
    ])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())

    linha = _linha(repo, sid)
    assert linha["estado"] == "concluida"
    assert linha["erro_codigo"] is None
    assert linha["tokens_entrada"] == 6000
    assert linha["tokens_saida"] == 600
    assert linha["ferramentas"] == 2
    assert linha["custo_usd"] == pytest.approx((6000 * 2.0 + 600 * 10.0) / 1_000_000)
    assert linha["terminada_em"] is not None
    relatorio = repo.ultimo_relatorio(CANAL)
    assert relatorio["sessao_id"] == sid
    assert relatorio["relatorio"]["achados"][0]["confianca"] == "baixa"

    primeira = modelo.recebidas[0]
    assert isinstance(primeira[0], SystemMessage)
    assert primeira[0].content.startswith(load_prompt("mente_canal_sistema"))
    assert isinstance(primeira[1], HumanMessage)
    prompt = load_prompt("mente_canal_agente_analista")
    assert primeira[1].content.startswith(prompt + "\n\n")
    contexto = json.loads(primeira[1].content[len(prompt) + 2:])
    assert set(contexto) == {
        "hoje", "notas", "ultimo_relatorio", "experimentos",
        "decisoes_pendentes", "recusas_recentes", "uso_semana",
        "resultados_do_dia", "dia_de_experimentos", "indicacoes",
    }
    assert [n["texto"] for n in contexto["notas"]] == ["nota antiga"]
    assert contexto["ultimo_relatorio"] is None
    nomes = {t["function"]["name"] for t in modelo.ferramentas_ligadas}
    assert {"emitir_relatorio", "gravar_nota"} <= nomes


def test_produtor_usa_o_prompt_dele(db, repo, settings, ativa):
    sid = preparar_agente(repo, settings, CANAL, "produtor", None)
    modelo = ModeloRoteirizado(respostas=["sem vídeo"])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())
    assert modelo.recebidas[0][1].content.startswith(load_prompt("mente_canal_agente_produtor"))


def test_sessao_legada_nao_roda_mais(db, repo, settings, ativa):
    # `ciclo_*` só é legível no Histórico; uma linha antiga que chegue à execução falha sem custo.
    sid = repo.abrir_sessao(CANAL, "ciclo_diario", None, "claude-sonnet-5-5")
    modelo = ModeloRoteirizado(respostas=["nunca"])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())
    linha = _linha(repo, sid)
    assert (linha["estado"], linha["erro_codigo"]) == ("falhou", "tipo_legado")
    assert modelo.recebidas == []


def test_ciclo_sem_relatorio_falha(db, repo, settings, ativa):
    # Um relatório de outra sessão não conta para esta.
    anterior = preparar_agente(repo, settings, CANAL, "analista", DONO)
    executar_sessao(db, settings, CANAL, anterior, leitores=_leitores(), modelo=ModeloRoteirizado(
        respostas=[AIMessage(content="", tool_calls=[_chamada("emitir_relatorio", RELATORIO)]), "ok"]
    ))
    assert _linha(repo, anterior)["estado"] == "concluida"

    sid = preparar_agente(repo, settings, CANAL, "analista", DONO)
    modelo = ModeloRoteirizado(respostas=["Acabei, sem relatório."])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())
    linha = _linha(repo, sid)
    assert linha["estado"] == "falhou"
    assert linha["erro_codigo"] == "sem_relatorio"


def test_teto_diario_gasto_nao_chama_modelo(db, repo, settings, ativa):
    anterior = preparar_agente(repo, settings, CANAL, "analista", DONO)
    _iniciar(repo, anterior)
    repo.registrar_gasto(anterior, 0, 0, 5.0)
    repo.fechar_sessao(anterior, "concluida", Uso())

    sid = preparar_agente(repo, settings, CANAL, "analista", DONO)
    modelo = ModeloRoteirizado(respostas=["nunca"])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())
    linha = _linha(repo, sid)
    assert linha["estado"] == "orcamento_esgotado"
    assert linha["erro_codigo"] == "custo_dia"
    assert linha["custo_usd"] == 0.0
    assert modelo.recebidas == []


def test_credencial_reconectar_nao_chama_modelo(db, repo, settings, ativa):
    for codigo in ("reconectar", "sem_autorizacao"):
        sid = preparar_agente(repo, settings, CANAL, "analista", DONO)
        modelo = ModeloRoteirizado(respostas=["nunca"])
        executar_sessao(
            db, settings, CANAL, sid, modelo=modelo,
            leitores=_leitores(conexao=lambda c=codigo: c),
        )
        linha = _linha(repo, sid)
        assert linha["estado"] == "falhou"
        assert linha["erro_codigo"] == codigo
        assert modelo.recebidas == []


def test_dono_sem_acesso_ao_canal_falha_sem_acesso(db, repo, settings, ativa):
    # Leitores reais: o dono não tem linha em acesso_canais.
    sid = preparar_agente(repo, settings, CANAL, "analista", DONO)
    modelo = ModeloRoteirizado(respostas=["nunca"])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo)
    linha = _linha(repo, sid)
    assert linha["estado"] == "falhou"
    assert linha["erro_codigo"] == "sem_acesso"
    assert modelo.recebidas == []


def test_modelo_sem_chave_falha_configuracao(db, repo, ativa, monkeypatch):
    monkeypatch.delenv("FORGE_ANTHROPIC_API_KEY", raising=False)
    settings = Settings(_env_file=None, mente_canal_provider="anthropic", anthropic_api_key=None)
    sid = preparar_agente(repo, settings, CANAL, "analista", DONO)
    executar_sessao(db, settings, CANAL, sid, leitores=_leitores())
    linha = _linha(repo, sid)
    assert linha["estado"] == "falhou"
    assert linha["erro_codigo"] == "configuracao"
    assert "API key ausente" in linha["erro"]


def test_conversa_reaberta_leva_historico(db, repo, settings, ativa):
    sid = preparar_conversa(repo, settings, CANAL, DONO, "Pergunta 1", None)
    m1 = ModeloRoteirizado(respostas=[AIMessage(content="Resposta 1", usage_metadata=_uso(100, 10))])
    executar_sessao(db, settings, CANAL, sid, modelo=m1, leitores=_leitores())
    assert _linha(repo, sid)["estado"] == "concluida"
    nomes = {t["function"]["name"] for t in m1.ferramentas_ligadas}
    assert "emitir_relatorio" not in nomes

    assert preparar_conversa(repo, settings, CANAL, DONO, "Pergunta 2", sid) == sid
    m2 = ModeloRoteirizado(respostas=[AIMessage(content="Resposta 2", usage_metadata=_uso(200, 20))])
    executar_sessao(db, settings, CANAL, sid, modelo=m2, leitores=_leitores())

    recebidas = m2.recebidas[0]
    assert isinstance(recebidas[0], SystemMessage)
    corpo = [(type(m), m.content) for m in recebidas[1:]]
    assert corpo == [
        (HumanMessage, "Pergunta 1"),
        (AIMessage, "Resposta 1"),
        (HumanMessage, "Pergunta 2"),
    ]
    linha = _linha(repo, sid)
    assert linha["estado"] == "concluida"
    assert linha["tokens_entrada"] == 300
    assert linha["tokens_saida"] == 30


def test_conversa_com_mente_pausada_roda_sem_gravar_nota(db, repo, settings, ativa):
    repo.pausar(CANAL, DONO)
    sid = preparar_conversa(repo, settings, CANAL, DONO, "Oi?", None)
    modelo = ModeloRoteirizado(respostas=["Olá."])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())
    assert _linha(repo, sid)["estado"] == "concluida"
    nomes = {t["function"]["name"] for t in modelo.ferramentas_ligadas}
    assert "gravar_nota" not in nomes


def test_ciclo_pausado_durante_sessao_fecha_pausada(db, repo, settings, ativa):
    sid = preparar_agente(repo, settings, CANAL, "analista", DONO)

    def resumo(inicio, fim):
        repo.pausar(CANAL, DONO)
        return {"views": 1}

    modelo = ModeloRoteirizado(respostas=[
        AIMessage(content="", tool_calls=[_chamada("resumo_canal")]),
        "nunca",
    ])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores(resumo_canal=resumo))
    linha = _linha(repo, sid)
    assert linha["estado"] == "pausada"
    assert len(modelo.recebidas) == 1


def test_excecao_inesperada_fecha_erro_interno(db, repo, settings, ativa):
    sid = preparar_agente(repo, settings, CANAL, "analista", DONO)

    def explode():
        raise RuntimeError("boom")

    modelo = ModeloRoteirizado(respostas=["nunca"])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores(conexao=explode))
    linha = _linha(repo, sid)
    assert linha["estado"] == "falhou"
    assert linha["erro_codigo"] == "erro_interno"
    assert "boom" in linha["erro"]
    assert modelo.recebidas == []


def test_executar_sessao_inexistente_nao_levanta(db, settings, ativa):
    executar_sessao(db, settings, CANAL, "nao-existe", leitores=_leitores())


def test_executar_sessao_ja_fechada_nao_chama_modelo_nem_reescreve(db, repo, settings, ativa):
    sid = preparar_agente(repo, settings, CANAL, "analista", DONO)
    _iniciar(repo, sid)
    repo.fechar_sessao(sid, "falhou", Uso(), "interrompida")
    antes = _linha(repo, sid)
    modelo = ModeloRoteirizado(respostas=["nunca"])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())
    assert modelo.recebidas == []
    assert _linha(repo, sid) == antes


def test_executar_sessao_de_outro_canal_recusada(db, repo, settings, ativa):
    repo.ativar("UC2", DONO)
    sid = preparar_agente(repo, settings, "UC2", "analista", DONO)
    modelo = ModeloRoteirizado(respostas=["nunca"])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())
    assert modelo.recebidas == []
    assert repo.sessao("UC2", sid)["estado"] == "na_fila"


def test_executar_sessao_na_fila_atras_de_outra_aguarda(db, repo, settings, ativa):
    from structlog.testing import capture_logs

    outra = repo.abrir_sessao(CANAL, "ciclo_diario", None, "claude-sonnet-5-5")
    sid = preparar_conversa(repo, settings, CANAL, DONO, "Oi?", None)
    modelo = ModeloRoteirizado(respostas=["nunca"])
    with capture_logs() as logs:
        executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())
    assert modelo.recebidas == []
    assert _linha(repo, sid)["estado"] == "na_fila"
    assert "mente_canal_sessao_aguarda_fila" in [x["event"] for x in logs]
    repo.fechar_sessao(outra, "concluida", Uso())
    modelo = ModeloRoteirizado(respostas=["Olá."])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())
    assert _linha(repo, sid)["estado"] == "concluida"


def test_executar_sessao_promove_com_o_agora_recebido(db, repo, settings, ativa):
    agora = datetime.now(UTC).replace(microsecond=0)
    sid = preparar_conversa(repo, settings, CANAL, DONO, "Oi?", None, agora=agora - timedelta(minutes=5))
    modelo = ModeloRoteirizado(respostas=["Olá."])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores(), agora=lambda: agora)
    linha = _linha(repo, sid)
    assert linha["estado"] == "concluida"
    assert linha["iniciada_em"] == agora.isoformat(timespec="microseconds")


def test_agente_de_outro_dia_expira_sem_chamar_o_modelo(db, repo, settings, ativa):
    ontem = datetime.now(UTC) - timedelta(days=1)
    sid = preparar_agente(repo, settings, CANAL, "produtor", None, agora=ontem)
    modelo = ModeloRoteirizado(respostas=["nunca"])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())
    assert modelo.recebidas == []
    assert (_linha(repo, sid)["estado"], _linha(repo, sid)["erro_codigo"]) == ("expirada", "dia_vencido")


def test_conversa_reaberta_na_fila_so_ganha_mensagem(db, repo, settings, ativa):
    outra = repo.abrir_sessao(CANAL, "ciclo_diario", None, "claude-sonnet-5-5")
    sid = preparar_conversa(repo, settings, CANAL, DONO, "Pergunta 1", None)
    ordem = _linha(repo, sid)["ordem_fila"]
    assert preparar_conversa(repo, settings, CANAL, DONO, "Pergunta 2", sid) == sid
    linha = _linha(repo, sid)
    assert (linha["estado"], linha["ordem_fila"]) == ("na_fila", ordem)
    assert [m["texto"] for m in linha["mensagens"]] == ["Pergunta 1", "Pergunta 2"]
    repo.fechar_sessao(outra, "concluida", Uso())
    modelo = ModeloRoteirizado(respostas=["Resposta"])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())
    assert [m.content for m in modelo.recebidas[0][1:]] == ["Pergunta 1", "Pergunta 2"]
    assert _linha(repo, sid)["estado"] == "concluida"


def test_modelo_e_preco_gravados_na_entrada_da_fila(db, repo, ativa, monkeypatch):
    outra = repo.abrir_sessao(CANAL, "ciclo_diario", None, "claude-sonnet-5-5")
    sid = preparar_conversa(repo, Settings(_env_file=None), CANAL, DONO, "Oi?", None)
    linha = _linha(repo, sid)
    assert linha["estado"] == "na_fila"
    assert (linha["provider"], linha["modelo"]) == ("claude", "claude-sonnet-5-5")
    assert (linha["preco_entrada_usd_mtok"], linha["preco_saida_usd_mtok"]) == (2.0, 10.0)
    repo.fechar_sessao(outra, "concluida", Uso())
    # O modelo trocou enquanto a sessão esperava: ela roda com o da entrada.
    de_agora = _settings_openai(
        mente_canal_preco_entrada_usd_mtok=100.0, mente_canal_preco_saida_usd_mtok=100.0
    )
    vistas = []

    def falso(st):
        vistas.append(st)
        return ModeloRoteirizado(respostas=[AIMessage(content="Olá", usage_metadata=_uso(1000, 500))])

    monkeypatch.setattr("forge.services.mente_canal.build_mente_canal_model", falso)
    executar_sessao(db, de_agora, CANAL, sid, leitores=_leitores())
    assert (vistas[0].mente_canal_provider, vistas[0].resolved_mente_canal_model) == (
        "claude", "claude-sonnet-5-5",
    )
    assert _linha(repo, sid)["custo_usd"] == pytest.approx((1000 * 2.0 + 500 * 10.0) / 1_000_000)


def test_sessao_varrida_no_meio_para_sem_nova_chamada(db, repo, settings, ativa):
    from forge.repositories.mente_canal import liberar_sessoes_orfas

    sid = preparar_agente(repo, settings, CANAL, "analista", DONO)

    def resumo(inicio, fim):
        liberar_sessoes_orfas(db)  # uma subida da API no meio do ciclo
        return {"views": 1}

    modelo = ModeloRoteirizado(respostas=[
        AIMessage(
            content="",
            tool_calls=[_chamada("resumo_canal"), _chamada("resumo_canal", cid="c2")],
            usage_metadata=_uso(1000, 100),
        ),
        "nunca",
    ])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores(resumo_canal=resumo))
    assert len(modelo.recebidas) == 1
    linha = _linha(repo, sid)
    assert linha["estado"] == "falhou"
    assert linha["erro_codigo"] == "interrompida"
    assert len(linha["passos"]) == 1
    # A sessão nunca foi fechada por esta execução, mas o que ela gastou conta no dia.
    assert repo.custo_do_dia(CANAL, _hoje(), SP) == pytest.approx(
        (1000 * 2.0 + 100 * 10.0) / 1_000_000
    )


def _settings_openai(**kw):
    return Settings(
        _env_file=None,
        mente_canal_provider="openai",
        mente_canal_model="gpt-x",
        openai_api_key="k-teste",
        **kw,
    )


def test_modelo_sem_preco_recusado_no_preparo(repo, ativa):
    settings = _settings_openai()
    with pytest.raises(ValueError, match="FORGE_MENTE_CANAL_PRECO_ENTRADA_USD_MTOK") as e:
        preparar_agente(repo, settings, CANAL, "analista", DONO)
    assert "FORGE_MENTE_CANAL_PRECO_SAIDA_USD_MTOK" in str(e.value)
    with pytest.raises(ValueError, match="FORGE_MENTE_CANAL_PRECO_ENTRADA_USD_MTOK"):
        preparar_conversa(repo, settings, CANAL, DONO, "Oi?", None)
    assert repo.sessao_em_andamento(CANAL) is None


def test_preparo_grava_provider_modelo_e_preco(repo, ativa):
    sid = preparar_agente(repo, Settings(_env_file=None), CANAL, "analista", DONO)
    s = repo.sessao_resumo(CANAL, sid)
    assert (s["provider"], s["modelo"]) == ("claude", "claude-sonnet-5-5")
    assert s["preco_entrada_usd_mtok"] == 2.0
    assert s["preco_saida_usd_mtok"] == 10.0


def test_execucao_usa_a_sessao_nao_as_settings_de_agora(db, repo, ativa, monkeypatch):
    sid = preparar_agente(repo, Settings(_env_file=None), CANAL, "analista", DONO)
    de_agora = Settings(
        _env_file=None, mente_canal_provider="anthropic", anthropic_api_key="k",
        mente_canal_model="claude-opus-5-5",
    )
    vistas = []

    def falso(st):
        vistas.append(st)
        raise RuntimeError("parou")

    monkeypatch.setattr("forge.services.mente_canal.build_mente_canal_model", falso)
    executar_sessao(db, de_agora, CANAL, sid, leitores=_leitores())
    assert vistas[0].mente_canal_provider == "claude"
    assert vistas[0].resolved_mente_canal_model == "claude-sonnet-5-5"
    assert vistas[0].mente_canal_preco_usd_mtok == (2.0, 10.0)


def test_execucao_cobra_pelo_preco_da_sessao(db, repo, ativa):
    sid = preparar_conversa(repo, Settings(_env_file=None), CANAL, DONO, "Oi?", None)
    de_agora = _settings_openai(
        mente_canal_preco_entrada_usd_mtok=100.0, mente_canal_preco_saida_usd_mtok=100.0
    )
    modelo = ModeloRoteirizado(respostas=[AIMessage(content="Olá", usage_metadata=_uso(1000, 500))])
    executar_sessao(db, de_agora, CANAL, sid, modelo=modelo, leitores=_leitores())
    assert _linha(repo, sid)["custo_usd"] == pytest.approx((1000 * 2.0 + 500 * 10.0) / 1_000_000)


def test_conversa_reaberta_mantem_modelo_sem_preco_atual(repo, settings, ativa):
    sid = preparar_conversa(repo, settings, CANAL, DONO, "Oi?", None)
    _iniciar(repo, sid)
    repo.fechar_sessao(sid, "concluida", Uso())
    assert preparar_conversa(repo, _settings_openai(), CANAL, DONO, "De novo?", sid) == sid
    assert _linha(repo, sid)["modelo"] == "claude-sonnet-5-5"
    assert len(_linha(repo, sid)["mensagens"]) == 2


def test_preco_sobrescrito_usado_no_custo(db, repo, ativa):
    settings = _settings_openai(
        mente_canal_preco_entrada_usd_mtok=1.0, mente_canal_preco_saida_usd_mtok=4.0
    )
    sid = preparar_conversa(repo, settings, CANAL, DONO, "Oi?", None)
    modelo = ModeloRoteirizado(respostas=[AIMessage(content="Olá", usage_metadata=_uso(1000, 500))])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())
    linha = _linha(repo, sid)
    assert linha["modelo"] == "gpt-x"
    assert linha["custo_usd"] == pytest.approx((1000 * 1.0 + 500 * 4.0) / 1_000_000)


def test_conversa_reaberta_conta_o_turno_novo_no_dia_de_hoje(db, repo, settings, ativa):
    sid = preparar_conversa(repo, settings, CANAL, DONO, "Pergunta 1", None)
    m1 = ModeloRoteirizado(respostas=[AIMessage(content="R1", usage_metadata=_uso(100_000, 0))])
    executar_sessao(db, settings, CANAL, sid, modelo=m1, leitores=_leitores())
    # O primeiro turno foi ontem: a sessão e o gasto dele ficam no dia anterior.
    ontem = datetime.now(UTC) - timedelta(days=1)
    with db.transaction(immediate=True) as conn:
        conn.execute("UPDATE mente_canal_sessoes SET iniciada_em=?", (ontem.isoformat(),))
        conn.execute(
            "UPDATE mente_canal_gastos SET criado_em=?",
            (ontem.isoformat(timespec="microseconds"),),
        )

    preparar_conversa(repo, settings, CANAL, DONO, "Pergunta 2", sid)
    m2 = ModeloRoteirizado(respostas=[AIMessage(content="R2", usage_metadata=_uso(0, 10_000))])
    executar_sessao(db, settings, CANAL, sid, modelo=m2, leitores=_leitores())

    hoje = _hoje()
    assert repo.custo_do_dia(CANAL, hoje, SP) == pytest.approx(0.1)
    assert repo.custo_do_dia(CANAL, hoje - timedelta(days=1), SP) == pytest.approx(0.2)
    assert _linha(repo, sid)["custo_usd"] == pytest.approx(0.3)


def _dados_do_canal(sistema: str) -> dict:
    """O bloco de dados do canal que fecha o prompt de sistema."""
    return json.loads(sistema.rsplit("## Este canal", 1)[1])


def _sistema_recebido(db, repo, settings, sid):
    modelo = ModeloRoteirizado(respostas=["Olá."])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())
    return modelo.recebidas[0][0].content


def test_prompt_de_sistema_leva_o_titulo_do_canal_do_dono(db, repo, settings, ativa):
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO contas(id, nome) VALUES (?, ?)", (DONO, DONO))
        conn.execute("INSERT INTO contas(id, nome) VALUES ('outra', 'outra')")
        conn.execute(
            "INSERT INTO acesso_canais(conta_id, canal_id, titulo) VALUES (?, ?, ?)",
            (DONO, CANAL, "Céu Profundo"),
        )
        conn.execute(
            "INSERT INTO acesso_canais(conta_id, canal_id, titulo) VALUES ('outra', ?, 'Errado')",
            (CANAL,),
        )
    sid = preparar_conversa(repo, settings, CANAL, DONO, "Oi?", None)
    sistema = _sistema_recebido(db, repo, settings, sid)
    assert "Conquistas Cósmicas" not in load_prompt("mente_canal_sistema")
    dados = _dados_do_canal(sistema)
    assert dados == {"canal_id": CANAL, "titulo": "Céu Profundo"}
    assert "Errado" not in sistema


def test_prompt_de_sistema_sem_titulo_usa_o_id_do_canal(db, repo, settings, ativa):
    sid = preparar_conversa(repo, settings, CANAL, DONO, "Oi?", None)
    sistema = _sistema_recebido(db, repo, settings, sid)
    assert _dados_do_canal(sistema) == {"canal_id": CANAL, "titulo": CANAL}


# --- estudos (Fase 2) ---------------------------------------------------------

REF = "UC" + "a" * 22
OUTRO = "UC" + "b" * 22


def _publicado(dias: float) -> str:
    return (datetime.now(UTC) - timedelta(days=dias)).isoformat().replace("+00:00", "Z")


class ColetorFalso:
    """Coletor público falso: um canal de referência com dois vídeos, sem rede."""

    def __init__(self, custos: dict[str, int] | None = None):
        self.custos = {"canal": 1, "videos_recentes": 1, "videos": 1, "destaques": 1,
                       "buscar": 100, **(custos or {})}
        self.chamadas: list[str] = []
        self.dados_videos = {
            v: {"video_id": v, "ref_canal_id": REF, "titulo": f"Título {v}", "descricao": "d",
                "tags": [], "categoria": "27", "publicado_em": _publicado(dias),
                "duracao_iso": "PT8M", "views": views, "likes": 1, "comentarios": 0,
                "thumbnail_url": None}
            for v, dias, views in (("videoUm0001", 40, 5000), ("videoDois02", 60, 800))
        }

    def _coleta(self, nome, operacao, dados):
        self.chamadas.append(nome)
        unidades = self.custos[nome]
        return Coleta(dados, unidades, [(operacao, unidades)] if unidades else [])

    def canal(self, *, canal_id=None, handle=None):
        dados = {"id": REF, "titulo": "Referência", "handle": "ref", "inscritos": 10,
                 "total_videos": 2, "playlist_uploads": "UUref"} if canal_id == REF else None
        return self._coleta("canal", "channels", dados)

    def canais_publicos(self, ids):
        return self._coleta("canal", "channels", [])

    def videos_recentes(self, playlist_id, maximo):
        return self._coleta("videos_recentes", "playlistItems", ["videoUm0001", "videoDois02"][:maximo])

    def videos(self, ids):
        return self._coleta(
            "videos", "videos", [dict(self.dados_videos[i]) for i in ids if i in self.dados_videos]
        )

    def destaques(self, canal_id):
        return self._coleta("destaques", "channelSections", [])

    def buscar(self, consulta, maximo):
        return self._coleta("buscar", "search", [])

    def transcricao(self, video_id):
        self.chamadas.append("transcricao")
        return ResultadoTranscricao("sem_transcricao", motivo="TranscriptsDisabled")

    def baixar_thumbnail(self, url, destino):
        self.chamadas.append("baixar_thumbnail")
        return False


@pytest.fixture
def settings_estudos(tmp_path):
    return Settings(_env_file=None, anthropic_api_key="k-teste",
                    mente_canal_estudos_dir=tmp_path / "estudos")


def _contexto_do_ciclo(modelo, prompt="mente_canal_agente_analista") -> dict:
    texto = modelo.recebidas[0][1].content
    return json.loads(texto[len(load_prompt(prompt)) + 2:])


def test_estudos_estuda_canal_e_registra_licao(db, repo, settings_estudos, ativa):
    sid = preparar_agente(repo, settings_estudos, CANAL, "estudos", DONO)
    coletor = ColetorFalso()
    estudos = EstudosMente(
        EstudosRepository(db), coletor, CANAL, sessao_id=sid, orcamento=None,
        settings=settings_estudos, agora=lambda: datetime.now(UTC),
    )
    licao = {"regra": "Título com número concreto", "confianca": "alta", "videos": ["videoUm0001", "videoDois02"]}
    modelo = ModeloRoteirizado(respostas=[
        AIMessage(content="", tool_calls=[_chamada("estudar_canal", {"canal_id": REF})]),
        AIMessage(content="", tool_calls=[_chamada("estudar_video", {"video_id": "videoUm0001"}, "c2")]),
        AIMessage(content="", tool_calls=[_chamada("registrar_licao", licao, "c3")]),
        "feito",
    ])
    executar_sessao(db, settings_estudos, CANAL, sid, modelo=modelo, leitores=_leitores(),
                    estudos=estudos)

    linha = _linha(repo, sid)
    assert linha["estado"] == "concluida"
    assert [(p["ferramenta"], p["estado"]) for p in linha["passos"]] == [
        ("estudar_canal", "ok"), ("estudar_video", "ok"), ("registrar_licao", "ok"),
    ]
    nomes = {t["function"]["name"] for t in modelo.ferramentas_ligadas}
    assert {"estudar_canal", "estudar_video", "registrar_licao", "listar_estudos"} <= nomes
    gravadas = EstudosRepository(db).licoes(CANAL)
    assert [(lc["sessao_id"], lc["amostra"], lc["confianca"], lc["videos"]) for lc in gravadas] == [
        (sid, 2, "baixa", ["videoUm0001", "videoDois02"])
    ]
    assert EstudosRepository(db).video(CANAL, "videoUm0001")["transcricao_estado"] == "sem_transcricao"


def test_cota_do_ciclo_esgotada_encerra_sessao(db, repo, tmp_path, ativa, monkeypatch):
    settings = Settings(_env_file=None, anthropic_api_key="k-teste",
                        mente_canal_estudos_dir=tmp_path / "estudos", mente_canal_max_cota_ciclo=2)
    coletor = ColetorFalso(custos={"destaques": 0})  # estudar_canal gasta 3 unidades
    clientes = []

    def coletor_real(youtube):
        clientes.append(youtube)
        return coletor

    monkeypatch.setattr("forge.services.mente_canal.coletor_real", coletor_real)
    sid = preparar_agente(repo, settings, CANAL, "estudos", DONO)
    modelo = ModeloRoteirizado(respostas=[
        AIMessage(content="", tool_calls=[
            _chamada("estudar_canal", {"canal_id": REF}),
            _chamada("listar_referencias", cid="c2"),
        ]),
        "nunca",
    ])
    # Sem `estudos` injetado: a sessão monta o seu a partir do cliente dos leitores.
    executar_sessao(db, settings, CANAL, sid, modelo=modelo,
                    leitores=_leitores(youtube=lambda: "cliente-youtube"))

    assert clientes == ["cliente-youtube"]
    linha = _linha(repo, sid)
    assert linha["estado"] == "orcamento_esgotado"
    assert linha["erro_codigo"] == "cota_youtube"
    assert len(modelo.recebidas) == 1
    assert [(p["ferramenta"], p["estado"]) for p in linha["passos"]] == [("estudar_canal", "ok")]
    assert EstudosRepository(db).cota_do_dia(CANAL, _hoje(), SP) == 3


def test_contexto_do_ciclo_leva_licoes_e_referencias(db, repo, settings, ativa):
    estudos_repo = EstudosRepository(db)
    licao_id = estudos_repo.gravar_licao(CANAL, None, "Gancho com pergunta", "baixa", 1, ["v1"])
    estudos_repo.salvar_referencia(CANAL, REF, titulo="Na lista", handle=None, estado="lista",
                                   origem="criador", origem_detalhe=None, conta=DONO)
    estudos_repo.salvar_referencia(CANAL, OUTRO, titulo="Sugerido", handle=None,
                                   estado="sugerido", origem="busca", origem_detalhe="x",
                                   conta=None)
    estudos_repo.gravar_licao("UC2", None, "de outro canal", "baixa", 1, ["v9"])

    sid = preparar_agente(repo, settings, CANAL, "estudos", DONO)
    modelo = ModeloRoteirizado(respostas=["sem estudo"])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())

    contexto = _contexto_do_ciclo(modelo, "mente_canal_agente_estudos")
    assert [(lc["id"], lc["regra"]) for lc in contexto["licoes"]] == [
        (licao_id, "Gancho com pergunta")
    ]
    assert [r["ref_canal_id"] for r in contexto["referencias"]] == [REF]


def test_prompt_de_sistema_fala_de_estudos():
    sistema = load_prompt("mente_canal_sistema")
    assert "terceiros" in sistema
    assert "retenção de vídeo de outro canal" in sistema.lower()


def test_contexto_do_ciclo_traz_experimentos_e_rebaixamentos(db, repo, settings, ativa):
    from forge.domain.mente_canal_experimentos import NovoFluxoMente
    from forge.services.mente_canal_experimentos import ExperimentosMente

    svc = ExperimentosMente(db, settings, CANAL)
    novo = svc.criar_fluxo(NovoFluxoMente(
        nome="Gancho curto", descricao="d", instrucoes="Abra com uma pergunta curta.",
        raciocinio="porque sim",
    ))
    svc.decidir(novo["fluxo_id"], novo["versao"], "rebaixar", conta=DONO, motivo="piorou a retenção")

    sid = preparar_agente(repo, settings, CANAL, "experimentos", DONO)
    modelo = ModeloRoteirizado(respostas=["sem relatório"])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())

    texto = modelo.recebidas[0][1].content
    contexto = _contexto_do_ciclo(modelo, "mente_canal_agente_experimentos")
    assert "piorou a retenção" in texto and novo["fluxo_id"] in texto
    assert [(r["fluxo_id"], r["motivo"]) for r in contexto["rebaixamentos_recentes"]] == [
        (novo["fluxo_id"], "piorou a retenção")
    ]
    versoes = {(e["fluxo_id"], e["versao"]): e for e in contexto["experimentos"]}
    entrada = versoes[(novo["fluxo_id"], novo["versao"])]
    assert entrada["estado"] == "rebaixado" and entrada["origem"] == "mente"
    assert "instrucoes" not in entrada


def test_prompts_falam_de_demanda_e_coleta_aberta():
    produtor = load_prompt("mente_canal_agente_produtor")
    assert "pesquisar_demanda" in produtor and "sem volume de busca" in produtor
    assert produtor.index("pesquisar_demanda") < produtor.index("Verifique o tema no acervo")
    assert "pesquisar_demanda" in load_prompt("mente_canal_pedido_video")
    sistema = load_prompt("mente_canal_sistema")
    assert "replays relativos, não retenção" in sistema
    assert "evidência no texto de uma análise ou lição" in sistema


def test_prompts_falam_de_experimentos():
    assert "nunca aprova, rebaixa nem promove" in load_prompt("mente_canal_sistema")
    assert "atualizar_placar" in load_prompt("mente_canal_agente_analista")
    semanal = load_prompt("mente_canal_agente_experimentos")
    # O Experimentos roda uma vez por semana: um fluxo por sessão é um por semana.
    assert "atualizar_placar" in semanal
    assert "no máximo um fluxo" in semanal and "rebaixou" in semanal
    assert semanal.index("analise_fluxos") < semanal.index("criar_fluxo")


# --- plano e execução (Fase 4) ---------------------------------------------


def _run_da_mente(db, *, status, sessao="s0"):
    from forge.services.control_plane import ControlPlaneService

    with db.transaction(immediate=True) as conn:
        _, run = ControlPlaneService.enfileirar(
            conn, tema="t", tese=None, priority=50,
            config_snapshot={"mente_canal": {"sessao_id": sessao}},
            workflow_version=1, git_commit="x", canal_id=CANAL)
        conn.execute("UPDATE runs SET status=? WHERE id=?", (status, run.id))
    return run.id


def test_ciclo_sincroniza_e_leva_contexto(db, repo, settings, ativa):
    run_id = _run_da_mente(db, status="failed")
    sid = preparar_agente(repo, settings, CANAL, "produtor", DONO)
    visto = {}

    class Espiao(ModeloRoteirizado):
        def invoke(self, *a, **k):
            if not visto:
                with db.connection() as conn:
                    visto["decisoes"] = conn.execute(
                        "SELECT tipo, run_id FROM mente_canal_decisoes WHERE canal_id=?", (CANAL,)
                    ).fetchall()
            return super().invoke(*a, **k)

    modelo = Espiao(respostas=["sem vídeo"])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())
    assert [(d[0], d[1]) for d in visto["decisoes"]] == [("run_reprovada", run_id)]
    contexto = _contexto_do_ciclo(modelo, "mente_canal_agente_produtor")
    assert [(d["tipo"], d["run_id"]) for d in contexto["decisoes_pendentes"]] == [("run_reprovada", run_id)]
    assert set(contexto["decisoes_pendentes"][0]) == {"id", "tipo", "titulo", "run_id", "fluxo_id", "versao"}
    assert contexto["recusas_recentes"] == []
    assert contexto["uso_semana"]["max_geracoes"] == settings.mente_canal_max_geracoes_semana


def test_conversa_nao_leva_contexto_do_plano(db, repo, settings, ativa):
    sid = preparar_conversa(repo, settings, CANAL, DONO, "oi", None)
    modelo = ModeloRoteirizado(respostas=["ola"])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())
    assert not any(isinstance(m, HumanMessage) and "uso_semana" in str(m.content) for m in modelo.recebidas[0])


def _modelo_que_emite_relatorio():
    return ModeloRoteirizado(respostas=[
        AIMessage(content="", tool_calls=[_chamada("emitir_relatorio", RELATORIO)], usage_metadata=_uso(10, 5)),
        "feito",
    ])


def test_sincronizacao_que_falha_nao_derruba_a_sessao(db, repo, settings, ativa, monkeypatch):
    from structlog.testing import capture_logs

    from forge.services.mente_canal_plano import PlanoMente

    def quebra(self):
        raise RuntimeError("falhou")

    monkeypatch.setattr(PlanoMente, "sincronizar_decisoes", quebra)
    sid = preparar_agente(repo, settings, CANAL, "analista", DONO)
    modelo = _modelo_que_emite_relatorio()
    with capture_logs() as logs:
        executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())
    assert modelo.recebidas, "o modelo foi chamado depois da falha da sincronização"
    assert repo.sessao(CANAL, sid)["estado"] == "concluida"
    eventos = [e for e in logs if e["event"] == "mente_canal_sincronizacao_falhou"]
    assert len(eventos) == 1 and eventos[0]["canal"] == CANAL and eventos[0]["tipo_erro"] == "RuntimeError"


def test_contexto_do_plano_que_falha_nao_derruba_o_ciclo(db, repo, settings, ativa, monkeypatch):
    from structlog.testing import capture_logs

    from forge.services.mente_canal_plano import PlanoMente

    def quebra(self, *a, **k):
        raise RuntimeError("falhou")

    monkeypatch.setattr(PlanoMente, "decisoes", quebra)
    sid = preparar_agente(repo, settings, CANAL, "analista", DONO)
    modelo = _modelo_que_emite_relatorio()
    with capture_logs() as logs:
        executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())
    assert repo.sessao(CANAL, sid)["estado"] == "concluida"
    eventos = [e for e in logs if e["event"] == "mente_canal_contexto_plano_falhou"]
    assert len(eventos) == 1 and eventos[0]["tipo_erro"] == "RuntimeError"
    contexto = _contexto_do_ciclo(modelo)
    assert not {"decisoes_pendentes", "recusas_recentes", "uso_semana"} & set(contexto)
    assert "notas" in contexto


def test_agendar_pela_ferramenta_grava_passo_de_recusa(db, repo, settings, ativa):
    run_id = _run_da_mente(db, status="completed")
    sid = preparar_agente(repo, settings, CANAL, "produtor", DONO)
    quando = (datetime.now(UTC) + timedelta(days=3)).isoformat()
    modelo = ModeloRoteirizado(respostas=[
        AIMessage("", tool_calls=[_chamada("agendar_publicacao", {"run_id": run_id, "publicar_em": quando})],
                  usage_metadata=_uso(10, 5)),
        "fim",
    ])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())
    passos = [p for p in repo.sessao(CANAL, sid)["passos"] if p["ferramenta"] == "agendar_publicacao"]
    assert len(passos) == 1
    assert passos[0]["estado"] == "recusado" and passos[0]["saida"]["recusado"] == "requer_aprovacao"


def test_prompts_falam_de_plano_e_execucao():
    sistema = load_prompt("mente_canal_sistema")
    assert "12 horas" in sistema and "recusou" in sistema and "contorná-la" in sistema
    produtor = load_prompt("mente_canal_agente_produtor")
    assert "agendar_publicacao" in produtor and "Agende" in produtor
    shorts = load_prompt("mente_canal_agente_shorts")
    assert "aprovar_short" in shorts and "gerar_shorts_derivados" in shorts
    assert "propostas_short" in shorts
    assert "propor_promocao" in load_prompt("mente_canal_agente_experimentos")


def test_produtor_sem_video_do_dia_falha(db, repo, settings, ativa):
    settings = settings.model_copy(update={"mente_canal_videos_por_dia": 1})
    sid = preparar_agente(repo, settings, CANAL, "produtor", DONO)
    executar_sessao(db, settings, CANAL, sid, modelo=ModeloRoteirizado(respostas=["fim"]), leitores=_leitores())
    linha = repo.sessao(CANAL, sid)
    assert linha["estado"] == "falhou" and linha["erro_codigo"] == "sem_video_do_dia"


def test_analista_nao_exige_video_do_dia(db, repo, settings, ativa):
    settings = settings.model_copy(update={"mente_canal_videos_por_dia": 1})
    sid = preparar_agente(repo, settings, CANAL, "analista", DONO)
    executar_sessao(db, settings, CANAL, sid, modelo=_modelo_que_emite_relatorio(), leitores=_leitores())
    assert repo.sessao(CANAL, sid)["estado"] == "concluida"


def test_produtor_com_video_do_dia_conclui(db, repo, settings, ativa):
    settings = settings.model_copy(update={"mente_canal_videos_por_dia": 1})
    _run_da_mente(db, status="queued")  # vídeo longo da Mente criado hoje
    sid = preparar_agente(repo, settings, CANAL, "produtor", DONO)
    modelo = ModeloRoteirizado(respostas=["Meta do dia cumprida."])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())
    assert repo.sessao(CANAL, sid)["estado"] == "concluida"
    uso = _contexto_do_ciclo(modelo, "mente_canal_agente_produtor")["uso_semana"]
    assert uso["geracoes_hoje"] == 1 and uso["meta_dia"] == 1


def test_prompts_mandam_gerar_o_video_do_dia():
    for nome in ("mente_canal_agente_produtor", "mente_canal_sistema"):
        assert "vídeo do dia" in load_prompt(nome)


# --- pedido de vídeo --------------------------------------------------------
def _executores_com_acervo(n=3):
    from forge.services.acervo import Passagem
    from forge.services.mente_canal_plano import ExecutoresMente

    passagens = [Passagem(path=f"l/{i}", book_id=1, book_title="Livro", text="trecho") for i in range(n)]
    return ExecutoresMente(gerar_lote=lambda *a: None, publicar=lambda *a: None,
                           cancelar_agendamento=lambda *a: None, buscar_acervo=lambda q: passagens,
                           julgar_passagens=lambda t, c, p: p, livros_acervo=lambda: [])


PAUTA = {"fluxo_id": "padrao", "tema": "Tema do pedido", "promessa": "p", "blocos": ["b"],
         "justificativa": "j", "origem": "criador"}


def test_preparar_pedido_exige_ativa_e_nao_pausada(repo, settings):
    from forge.services.mente_canal import preparar_pedido_video

    with pytest.raises(MenteInativa):
        preparar_pedido_video(repo, settings, CANAL, DONO, "Tema")
    repo.ativar(CANAL, DONO)
    repo.pausar(CANAL, DONO)
    with pytest.raises(MentePausada):
        preparar_pedido_video(repo, settings, CANAL, DONO, "Tema")
    repo.retomar(CANAL, DONO)
    sid = preparar_pedido_video(repo, settings, CANAL, DONO, "  Buracos negros  ")
    linha = _linha(repo, sid)
    assert linha["tipo"] == "pedido_video" and linha["conta_id"] == DONO
    assert [(m["papel"], m["texto"]) for m in linha["mensagens"]] == [
        ("criador", "Pedido de vídeo: Buracos negros")]
    # Com outra sessão em andamento o pedido entra na fila, sem recusa.
    _iniciar(repo, sid)
    outro = preparar_pedido_video(repo, settings, CANAL, DONO, None)
    assert repo.lugar_na_fila(CANAL, outro)["posicao"] == 1


def test_pedido_sem_tema_grava_mensagem_de_tema_livre(repo, settings, ativa):
    from forge.services.mente_canal import preparar_pedido_video

    sid = preparar_pedido_video(repo, settings, CANAL, DONO, None)
    assert [m["texto"] for m in _linha(repo, sid)["mensagens"]] == ["Pedido de vídeo, tema livre"]


def test_pedido_gera_video_fecha_concluida_sem_relatorio_nem_meta_do_dia(db, repo, settings, ativa):
    from forge.services.mente_canal import preparar_pedido_video

    settings = settings.model_copy(update={"mente_canal_videos_por_dia": 1})
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO contas(id, nome) VALUES (?, ?)", (DONO, DONO))
        conn.execute("INSERT INTO acesso_canais(conta_id, canal_id, titulo) VALUES (?, ?, 't')", (DONO, CANAL))
    sid = preparar_pedido_video(repo, settings, CANAL, DONO, "Tema do pedido")
    modelo = ModeloRoteirizado(respostas=[
        AIMessage("", tool_calls=[_chamada("verificar_tema", {
            "tema": "Tema do pedido", "eixo": "autoconhecimento", "consultas": ["black holes"]}, "c1")], usage_metadata=_uso(10, 5)),
        AIMessage("", tool_calls=[_chamada("gerar_video", PAUTA, "c2")], usage_metadata=_uso(10, 5)),
        AIMessage("Gerei o vídeo.", usage_metadata=_uso(10, 5)),
    ])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores(),
                    executores=_executores_com_acervo())
    linha = _linha(repo, sid)
    assert linha["estado"] == "concluida" and linha["erro_codigo"] is None
    assert repo.ultimo_relatorio(CANAL) is None
    passos = {p["ferramenta"]: p for p in linha["passos"]}
    assert passos["gerar_video"]["estado"] == "ok", passos["gerar_video"]
    with db.connection() as conn:
        snap = json.loads(conn.execute(
            "SELECT config_snapshot_json FROM runs WHERE canal_id=?", (CANAL,)).fetchone()[0])
    assert snap["mente_canal"] == {"sessao_id": sid, "pedido": True}


def test_pedido_recusado_por_falta_de_sustentacao_conclui_sem_gerar(db, repo, settings, ativa):
    from forge.services.mente_canal import preparar_pedido_video

    sid = preparar_pedido_video(repo, settings, CANAL, DONO, "Tema do pedido")
    modelo = ModeloRoteirizado(respostas=[
        AIMessage("", tool_calls=[_chamada("verificar_tema", {
            "tema": "Tema do pedido", "eixo": "autoconhecimento", "consultas": ["black holes"]}, "c1")], usage_metadata=_uso(10, 5)),
        "O acervo não sustenta esse tema.",
    ])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores(),
                    executores=_executores_com_acervo(n=1))
    assert _linha(repo, sid)["estado"] == "concluida"
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0


def test_pedido_leva_contexto_com_tema_e_sem_emitir_relatorio(db, repo, settings, ativa):
    from forge.services.mente_canal import preparar_pedido_video

    sid = preparar_pedido_video(repo, settings, CANAL, DONO, "Tema do pedido")
    modelo = ModeloRoteirizado(respostas=["nada a fazer"])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores(),
                    executores=_executores_com_acervo())
    contexto = _contexto_do_ciclo(modelo, "mente_canal_pedido_video")
    assert contexto["pedido"] == {"tema": "Tema do pedido", "indicacao_id": IndicacoesRepository(db).do_pedido(sid)["id"]}
    assert {"uso_semana", "decisoes_pendentes", "recusas_recentes", "licoes"} <= set(contexto)
    nomes = {t["function"]["name"] for t in modelo.ferramentas_ligadas}
    assert "emitir_relatorio" not in nomes and {"verificar_tema", "gerar_video"} <= nomes


def test_pedido_sem_tema_leva_pedido_nulo(db, repo, settings, ativa):
    from forge.services.mente_canal import preparar_pedido_video

    sid = preparar_pedido_video(repo, settings, CANAL, DONO, None)
    modelo = ModeloRoteirizado(respostas=["ok"])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores(),
                    executores=_executores_com_acervo())
    assert _contexto_do_ciclo(modelo, "mente_canal_pedido_video")["pedido"] == {"tema": None, "indicacao_id": None}


def test_prompts_mandam_verificar_o_tema_no_acervo():
    for nome in ("mente_canal_agente_produtor", "mente_canal_sistema"):
        assert "verificar_tema" in load_prompt(nome)
    pedido = load_prompt("mente_canal_pedido_video")
    assert "verificar_tema" in pedido and "gerar_video" in pedido and "uma vez" in pedido


def test_pedido_pausado_no_meio_para_como_os_ciclos(db, repo, settings, ativa):
    from forge.services.mente_canal import preparar_pedido_video

    sid = preparar_pedido_video(repo, settings, CANAL, DONO, "Tema do pedido")

    def resumo(inicio, fim):
        repo.pausar(CANAL, DONO)
        return {"views": 1}

    modelo = ModeloRoteirizado(respostas=[
        AIMessage(content="", tool_calls=[_chamada("resumo_canal")]),
        "nunca",
    ])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores(resumo_canal=resumo),
                    executores=_executores_com_acervo())
    assert _linha(repo, sid)["estado"] == "pausada" and len(modelo.recebidas) == 1
    # A indicação do pedido fecha no fim da sessão, também na pausa.
    ind = IndicacoesRepository(db).do_pedido(sid)
    assert ind["estado"] == "reprovada" and ind["motivo_codigo"] == "pedido_sem_video"


def test_pedido_que_esgota_o_orcamento_fecha_a_indicacao(db, repo, settings, ativa):
    from forge.domain.mente_canal_agentes import TetosParciais
    from forge.services.mente_canal import preparar_pedido_video

    settings = settings.model_copy(update={
        "mente_canal_tetos_agentes": {"produtor": TetosParciais(max_ferramentas=1)}})
    sid = preparar_pedido_video(repo, settings, CANAL, DONO, "Tema do pedido")
    modelo = ModeloRoteirizado(respostas=[
        AIMessage("", tool_calls=[_chamada("ler_notas", {}, f"c{i}")], usage_metadata=_uso(10, 5))
        for i in range(3)
    ])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores(),
                    executores=_executores_com_acervo())
    assert _linha(repo, sid)["estado"] == "orcamento_esgotado"
    ind = IndicacoesRepository(db).do_pedido(sid)
    assert ind["estado"] == "reprovada" and ind["motivo_codigo"] == "pedido_sem_video"


def test_pedido_com_excecao_no_loop_fecha_a_indicacao(db, repo, settings, ativa, monkeypatch):
    from forge.services.mente_canal import preparar_pedido_video

    def quebra(*a, **kw):
        raise RuntimeError("loop caiu")

    monkeypatch.setattr("forge.services.mente_canal.executar_loop", quebra)
    sid = preparar_pedido_video(repo, settings, CANAL, DONO, "Tema do pedido")
    executar_sessao(db, settings, CANAL, sid, modelo=ModeloRoteirizado(respostas=["nunca"]),
                    leitores=_leitores(), executores=_executores_com_acervo())
    linha = _linha(repo, sid)
    assert linha["estado"] == "falhou" and linha["erro_codigo"] == "erro_interno"
    ind = IndicacoesRepository(db).do_pedido(sid)
    assert ind["estado"] == "reprovada" and ind["motivo_codigo"] == "pedido_sem_video"


@pytest.mark.parametrize("ferramenta,args,causa", [
    ("gerar_video", PAUTA, "tema_nao_verificado"),
    ("verificar_tema", {"tema": "Tema do pedido", "eixo": "autoconhecimento", "consultas": ["black holes"]}, "acervo_indisponivel"),
])
def test_ciclo_sem_video_do_dia_diz_a_causa_da_recusa(db, repo, settings, ativa, ferramenta, args, causa):
    from forge.services.acervo import AcervoIndisponivel

    settings = settings.model_copy(update={"mente_canal_videos_por_dia": 1})
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO contas(id, nome) VALUES (?, ?)", (DONO, DONO))
        conn.execute("INSERT INTO acesso_canais(conta_id, canal_id, titulo) VALUES (?, ?, 't')", (DONO, CANAL))
    executores = _executores_com_acervo()
    if causa == "acervo_indisponivel":
        def fora(q):
            raise AcervoIndisponivel("fora")
        executores = type(executores)(
            gerar_lote=executores.gerar_lote, publicar=executores.publicar,
            cancelar_agendamento=executores.cancelar_agendamento, buscar_acervo=fora,
            julgar_passagens=executores.julgar_passagens, livros_acervo=executores.livros_acervo)
    sid = preparar_agente(repo, settings, CANAL, "produtor", DONO)
    modelo = ModeloRoteirizado(respostas=[
        AIMessage("", tool_calls=[_chamada(ferramenta, args, "c1")], usage_metadata=_uso(10, 5)),
        "fim",
    ])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores(), executores=executores)
    linha = _linha(repo, sid)
    assert linha["estado"] == "falhou" and linha["erro_codigo"] == "sem_video_do_dia"
    assert causa in linha["erro"]


@pytest.mark.parametrize("codigo", [
    "eixo_repetido", "autor_repetido", "tema_parecido", "familia_repetida", "limite_julgamentos",
    "limite_verificacoes"])
@pytest.mark.parametrize("ferramenta", ["verificar_tema", "gerar_video"])
def test_causa_familia_repetida_no_erro_da_sessao(db, repo, settings, ativa, codigo, ferramenta):
    from forge.services.mente_canal import _causa_da_falta_de_video

    sid = preparar_agente(repo, settings, CANAL, "produtor", DONO)
    repo.adicionar_passo(sid, ferramenta, {}, {"recusado": codigo, "mensagem": "m"}, "recusado", 1)
    assert codigo in _causa_da_falta_de_video(repo, CANAL, sid)


def _verificacao_travada(trava="autor_repetido"):
    """Saída realista de `verificar_tema` sustentado mas travado: 15 passagens de 300 caracteres."""
    return {
        "tema": "Tema", "consultas": ["a b c"],
        "passagens": [{"path": f"l/{i}", "livro": "Livro", "autores": ["Epictetus", "Arrian"],
                       "trecho": "x" * 300} for i in range(15)],
        "recebidas": 20, "aprovadas": 15, "descartadas_por_autor": 0, "juiz": "aplicado",
        "fontes_distintas": 15, "livros": ["Livro"], "minimo": 3, "sustentado": True,
        "variedade": {"eixo": "estoicismo", "familia": "f", "autores_principais": ["Arrian", "Epictetus"],
                      "julgada": True, "liberada": False, "trava": trava},
    }


def test_causa_verificacao_ok_travada_pelo_rodizio(db, repo, settings, ativa):
    from forge.domain.mente_canal_plano import VerificarTema
    from forge.services.mente_canal import _causa_da_falta_de_video
    from forge.services.mente_canal_execucao import Ferramenta, executar_ferramenta

    sid = preparar_agente(repo, settings, CANAL, "produtor", DONO)
    ferramentas = {"verificar_tema": Ferramenta("verificar_tema", "d", VerificarTema,
                                                lambda e: _verificacao_travada())}
    executar_ferramenta(repo, sid, ferramentas, "verificar_tema",
                        {"tema": "Tema", "eixo": "estoicismo", "consultas": ["a b c"]})
    assert "autor_repetido" in _causa_da_falta_de_video(repo, CANAL, sid)


def test_causa_verificacao_ok_liberada_nao_e_causa(db, repo, settings, ativa):
    from forge.services.mente_canal import _causa_da_falta_de_video

    sid = preparar_agente(repo, settings, CANAL, "produtor", DONO)
    saida = _verificacao_travada()
    saida["variedade"].update(liberada=True, trava=None)
    repo.adicionar_passo(sid, "verificar_tema", {}, saida, "ok", 1)
    assert _causa_da_falta_de_video(repo, CANAL, sid) == ""


@pytest.mark.parametrize("limite,anterior", [
    ("limite_verificacoes", "autor_repetido"), ("limite_julgamentos", "tema_parecido"),
    ("limite_verificacoes", "familia_repetida")])
def test_causa_limite_diz_a_ultima_recusa_de_variedade(db, repo, settings, ativa, limite, anterior):
    from forge.services.mente_canal import _causa_da_falta_de_video

    sid = preparar_agente(repo, settings, CANAL, "produtor", DONO)
    repo.adicionar_passo(sid, "verificar_tema", {}, {"recusado": "eixo_repetido", "mensagem": "m"}, "recusado", 1)
    if anterior == "autor_repetido":
        repo.adicionar_passo(sid, "verificar_tema", {}, _verificacao_travada(), "ok", 1)
    else:
        repo.adicionar_passo(sid, "verificar_tema", {}, {"recusado": anterior, "mensagem": "m"}, "recusado", 1)
    repo.adicionar_passo(sid, "verificar_tema", {}, {"sustentado": False, "passagens": []}, "ok", 1)
    repo.adicionar_passo(sid, "verificar_tema", {}, {"recusado": limite, "mensagem": "m"}, "recusado", 1)
    assert f"{limite} depois de {anterior}" in _causa_da_falta_de_video(repo, CANAL, sid)


def test_causa_limite_sem_recusa_de_variedade_antes(db, repo, settings, ativa):
    from forge.services.mente_canal import _causa_da_falta_de_video

    sid = preparar_agente(repo, settings, CANAL, "produtor", DONO)
    repo.adicionar_passo(sid, "verificar_tema", {}, {"sustentado": False, "passagens": []}, "ok", 1)
    repo.adicionar_passo(sid, "verificar_tema", {}, {"recusado": "limite_verificacoes", "mensagem": "m"},
                         "recusado", 1)
    causa = _causa_da_falta_de_video(repo, CANAL, sid)
    assert "limite_verificacoes" in causa and "depois de" not in causa


def test_ciclo_sem_video_do_dia_sem_recusa_nao_cita_causa(db, repo, settings, ativa):
    settings = settings.model_copy(update={"mente_canal_videos_por_dia": 1})
    sid = preparar_agente(repo, settings, CANAL, "produtor", DONO)
    executar_sessao(db, settings, CANAL, sid, modelo=ModeloRoteirizado(respostas=["fim"]), leitores=_leitores())
    erro = _linha(repo, sid)["erro"]
    assert "tema_nao_verificado" not in erro and "acervo_indisponivel" not in erro


def test_prompts_dizem_que_o_tema_e_curto_e_igual_nos_dois_passos():
    for nome in ("mente_canal_pedido_video", "mente_canal_sistema", "mente_canal_agente_produtor"):
        texto = load_prompt(nome)
        assert "200 caracteres" in texto and "exatamente o mesmo" in texto, nome
        if nome != "mente_canal_pedido_video":
            assert "nesta execução" in texto, nome


def test_prompts_mandam_consultar_o_catalogo_e_limitam_as_verificacoes():
    for nome in ("mente_canal_pedido_video", "mente_canal_sistema", "mente_canal_agente_produtor"):
        texto = load_prompt(nome)
        assert "catalogo_acervo" in texto, nome
        assert "max_verificacoes" in texto or "verificações" in texto, nome


class _AbertoFalso:
    def __init__(self, bloqueado_ate):
        self.bloqueado_ate = bloqueado_ate

    def estado(self):
        return {"ligada": True, "bloqueado_ate": self.bloqueado_ate, "chamadas": 0,
                "max_chamadas": 60}


def _ciclo_com_aberto(db, repo, settings, aberto):
    sid = preparar_agente(repo, settings, CANAL, "produtor", DONO)
    estudos = EstudosMente(
        EstudosRepository(db), ColetorFalso(), CANAL, sessao_id=sid, orcamento=None,
        settings=settings, agora=lambda: datetime.now(UTC), aberto=aberto,
    )
    modelo = ModeloRoteirizado(respostas=["sem vídeo"])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores(), estudos=estudos)
    return sid, modelo


def test_contexto_mostra_coleta_bloqueada(db, repo, settings, ativa):
    ate = (datetime.now(UTC) + timedelta(hours=3)).isoformat()
    _, modelo = _ciclo_com_aberto(db, repo, settings, _AbertoFalso(ate))
    assert _contexto_do_ciclo(modelo, "mente_canal_agente_produtor")["coleta_aberta"] == f"bloqueada até {ate}"


def test_contexto_sem_bloqueio_nao_traz_coleta(db, repo, settings, ativa):
    passado = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    for aberto in (_AbertoFalso(None), _AbertoFalso(passado)):
        _, modelo = _ciclo_com_aberto(db, repo, settings, aberto)
        assert "coleta_aberta" not in _contexto_do_ciclo(modelo, "mente_canal_agente_produtor")


def test_estudos_da_sessao_montam_coletor_aberto_e_cota_zero(db, settings, monkeypatch):
    from forge.services import mente_canal as mc

    montados = []

    class Coletor(_AbertoFalso):
        pass

    monkeypatch.setattr(mc, "coletor_aberto_real", lambda s: montados.append(1) or Coletor(None))
    monkeypatch.setattr(mc, "coletor_real", lambda yt: ColetorFalso())
    leitores = _leitores(youtube=lambda: object())
    repo_estudos = EstudosRepository(db)
    ligada = settings.model_copy(update={"mente_canal_coleta_aberta": True})
    estudos = mc._montar_estudos(db, ligada, repo_estudos, leitores, CANAL, "s1", None,
                                 lambda: datetime.now(UTC))
    assert montados == [1] and estudos.aberto is not None and estudos.demanda is not None
    assert estudos.no_catalogo("dQw4w9WgXcQ") is False
    estudos.demanda.ao_chamar("aberta.sugestoes")
    with db.connection() as conn:
        linhas = conn.execute(
            "SELECT sessao_id, operacao, unidades FROM mente_canal_cota WHERE canal_id=?", (CANAL,)
        ).fetchall()
    assert [tuple(r) for r in linhas] == [("s1", "aberta.sugestoes", 0)]

    desligada = ligada.model_copy(update={"mente_canal_coleta_aberta": False})
    sem = mc._montar_estudos(db, desligada, repo_estudos, leitores, CANAL, "s2", None,
                             lambda: datetime.now(UTC))
    assert sem.aberto is None and sem.demanda is None and montados == [1]


class _AbertoComDemanda(_AbertoFalso):
    """Coletor aberto falso que responde à demanda e conta as idas à rede."""

    def __init__(self):
        super().__init__(None)
        self.idas = []

    def sugestoes(self, termo):
        from forge.services.mente_canal_coleta_aberta import ResultadoAberto

        self.idas.append(("sugestoes", termo))
        return ResultadoAberto("ok", [f"{termo} explicado"], operacao="aberta.sugestoes")

    def buscar_videos(self, consulta, maximo):
        from forge.services.mente_canal_coleta_aberta import ResultadoAberto

        self.idas.append(("busca", consulta))
        return ResultadoAberto("ok", [], operacao="aberta.busca")


def _sessao_com_coleta_aberta(monkeypatch, settings):
    from forge.services import mente_canal as mc

    coletor = _AbertoComDemanda()
    monkeypatch.setattr(mc, "coletor_aberto_real", lambda s: coletor)
    monkeypatch.setattr(mc, "coletor_real", lambda yt: ColetorFalso())
    ligada = settings.model_copy(update={"mente_canal_coleta_aberta": True})
    return coletor, ligada, _leitores(youtube=lambda: object())


def _cota(db):
    with db.connection() as conn:
        return [tuple(r) for r in conn.execute(
            "SELECT sessao_id, operacao, unidades FROM mente_canal_cota WHERE canal_id=? ORDER BY id",
            (CANAL,))]


VERIFICACAO = {"tema": "Buracos negros", "eixo": "autoconhecimento", "consultas": ["black holes"]}


def test_verificar_tema_na_sessao_usa_a_demanda_da_sessao_e_registra_cota(
        db, repo, settings, ativa, monkeypatch):
    coletor, ligada, leitores = _sessao_com_coleta_aberta(monkeypatch, settings)
    sid = preparar_agente(repo, ligada, CANAL, "produtor", DONO)
    modelo = ModeloRoteirizado(respostas=[
        AIMessage("", tool_calls=[_chamada("verificar_tema", VERIFICACAO, "c1")]),
        "fim",
    ])
    executar_sessao(db, ligada, CANAL, sid, modelo=modelo, leitores=leitores,
                    executores=_executores_com_acervo())
    passo = _linha(repo, sid)["passos"][0]
    assert passo["ferramenta"] == "verificar_tema" and passo["estado"] == "ok"
    assert "demanda" in json.dumps(passo["saida"], ensure_ascii=False)
    assert [nome for nome, _ in coletor.idas] == ["sugestoes", "busca"]
    assert _cota(db) == [(sid, "aberta.sugestoes", 0), (sid, "aberta.busca", 0)]


def test_verificar_tema_com_mente_pausada_pula_a_demanda(db, repo, settings, ativa, monkeypatch):
    coletor, ligada, leitores = _sessao_com_coleta_aberta(monkeypatch, settings)
    repo.pausar(CANAL, DONO)
    sid = preparar_conversa(repo, ligada, CANAL, DONO, "O acervo cobre buracos negros?", None)
    modelo = ModeloRoteirizado(respostas=[
        AIMessage("", tool_calls=[_chamada("verificar_tema", VERIFICACAO, "c1")]),
        "Cobre.",
    ])
    executar_sessao(db, ligada, CANAL, sid, modelo=modelo, leitores=leitores,
                    executores=_executores_com_acervo())
    passo = _linha(repo, sid)["passos"][0]
    assert passo["ferramenta"] == "verificar_tema" and passo["estado"] == "ok"
    saida = json.dumps(passo["saida"])
    assert "sustentado" in saida and "demanda" not in saida
    assert coletor.idas == [] and _cota(db) == []


def test_coletor_aberto_que_falha_ao_montar_deixa_a_sessao_sem_ferramentas_abertas(
        db, settings, monkeypatch):
    from forge.services import mente_canal as mc
    from forge.services.mente_canal_ferramentas import montar_ferramentas

    def quebra(s):
        raise RuntimeError("yt-dlp ausente")

    monkeypatch.setattr(mc, "coletor_aberto_real", quebra)
    monkeypatch.setattr(mc, "coletor_real", lambda yt: ColetorFalso())
    ligada = settings.model_copy(update={"mente_canal_coleta_aberta": True})
    estudos = mc._montar_estudos(db, ligada, EstudosRepository(db), _leitores(youtube=lambda: object()),
                                 CANAL, "s1", None, lambda: datetime.now(UTC))
    assert estudos.aberto is None and estudos.demanda is None
    assert estudos.no_catalogo("dQw4w9WgXcQ") is False
    fs = montar_ferramentas(_leitores(), MenteRepository(db), CANAL, "s1", tipo="ciclo_manual",
                            pausada=False, estudos=estudos)
    assert "estudar_video" in fs
    assert not {"pesquisar_demanda", "buscar_videos", "ler_comentarios"} & set(fs)


def test_prompts_do_produtor_citam_estado_variedade_e_origem():
    for nome in ("mente_canal_pedido_video", "mente_canal_agente_produtor"):
        texto = load_prompt(nome)
        assert "estado_variedade" in texto, nome
        assert "origem" in texto, nome
        assert "reserva_acervo" in texto, nome
    pedido = load_prompt("mente_canal_pedido_video")
    assert "`criador`" in pedido and "origem" in pedido
    assert "liberada" in load_prompt("mente_canal_agente_produtor")
    # o pedido só gera com a pauta liberada pelo rodízio, como o Produtor
    assert "`variedade.liberada: true`" in pedido
    # tema do criador não sustentado: não gera; tema livre: tenta a próxima fonte (sem contradição)
    assert "(com `tema: null`, tente outra pauta antes de desistir)" not in pedido
    for nome in ("mente_canal_sistema", "mente_canal_agente_produtor"):
        assert "descartadas_por_autor" in load_prompt(nome), nome
    for nome in ("mente_canal_agente_produtor", "mente_canal_sistema", "mente_canal_pedido_video"):
        for linha in load_prompt(nome).splitlines():
            for frase in linha.split(". "):
                assert not ("limite_julgamentos" in frase and "tente outra pauta" in frase), nome
    assert "estado_variedade" in load_prompt("mente_canal_sistema")


def test_prompts_do_produtor_dizem_que_gerar_video_rejulga_a_indicacao():
    frases = load_prompt("mente_canal_agente_produtor").replace("\n", " ").split(". ")
    assert any("tema_parecido" in f and "gerar_video" in f and "indicação" in f for f in frases)


def test_prompts_falam_do_quadro():
    produtor = load_prompt("mente_canal_agente_produtor")
    assert "indicacao_id" in produtor and "indicacoes" in produtor and "listar_indicacoes" in produtor
    assert "verificacao_valida" in produtor and "reserva_acervo" in produtor
    for nome in ("mente_canal_agente_estudos", "mente_canal_agente_analista"):
        texto = load_prompt(nome)
        assert "indicar_pauta" in texto and "verificar_tema" in texto and "catalogo_acervo" in texto, nome
        # A trava do rodízio é informação para quem indica, não impedimento.
        assert "trava" in texto, nome
    assert '`origem: "estudo"`' in load_prompt("mente_canal_agente_estudos")
    analista = load_prompt("mente_canal_agente_analista")
    assert "emitir_relatorio" in analista and '`origem: "analise"`' in analista and "dado_canal" in analista
    assert "mesmo sem" in analista
    pedido = load_prompt("mente_canal_pedido_video")
    assert "pedido.indicacao_id" in pedido and "indicacoes" in pedido
    assert "verificar_tema" in pedido and "gerar_video" in pedido and "uma vez" in pedido
    # A pauta do quadro gera com o tema da indicação; a verificação gravada nela vale 7 dias.
    assert "exatamente o tema da indicação" in pedido
    assert "vale só nesta execução" in pedido and "gravada numa indicação do quadro vale 7 dias" in pedido


def test_prompts_so_citam_ferramentas_do_agente():
    import re

    from forge.services.mente_canal_ferramentas import FERRAMENTAS_AGENTE, PEDIDO_VIDEO

    todas = set().union(*FERRAMENTAS_AGENTE.values()) | {"emitir_relatorio"}
    for nome, conjunto in [*((f"mente_canal_agente_{a}", c) for a, c in FERRAMENTAS_AGENTE.items()),
                           ("mente_canal_pedido_video", PEDIDO_VIDEO)]:
        citadas = set(re.findall(r"`([a-z_]+)`", load_prompt(nome))) & todas
        assert citadas <= conjunto | {"emitir_relatorio"}, (nome, citadas - conjunto)


# --- sessões de agente -------------------------------------------------------


def test_preparar_agente_exige_ativa_e_nao_pausada_e_deduplica(repo, settings):
    from forge.services.mente_canal import preparar_agente

    with pytest.raises(MenteInativa):
        preparar_agente(repo, settings, CANAL, "produtor", None)
    repo.ativar(CANAL, DONO)
    repo.pausar(CANAL, DONO)
    with pytest.raises(MentePausada):
        preparar_agente(repo, settings, CANAL, "produtor", None)
    repo.retomar(CANAL, DONO)
    repo.ligar_agente(CANAL, "shorts", False, DONO)  # desligado não impede "Rodar agora"
    agora = datetime(2026, 12, 7, 13, 0, tzinfo=UTC)
    sid = preparar_agente(repo, settings, CANAL, "shorts", DONO, agora=agora)
    linha = _linha(repo, sid)
    assert (linha["tipo"], linha["estado"], linha["conta_id"]) == ("shorts", "na_fila", DONO)
    assert linha["enfileirada_em"] == "2026-12-07T13:00:00.000000+00:00"
    assert preparar_agente(repo, settings, CANAL, "shorts", DONO, agora=agora) == sid


def test_preparar_agente_troca_rodada_de_ontem_presa_na_fila(repo, settings):
    from forge.services.mente_canal import preparar_agente

    repo.ativar(CANAL, DONO)
    repo.abrir_sessao(CANAL, "conversa", DONO, "m")  # prende a fila
    ontem = datetime(2026, 12, 6, 13, 0, tzinfo=UTC)
    velha = preparar_agente(repo, settings, CANAL, "produtor", None, agora=ontem)
    nova = preparar_agente(repo, settings, CANAL, "produtor", None,
                           agora=datetime(2026, 12, 7, 13, 0, tzinfo=UTC))
    assert nova != velha
    assert (_linha(repo, velha)["estado"], _linha(repo, velha)["erro_codigo"]) == ("expirada", "dia_vencido")
    assert _linha(repo, nova)["estado"] == "na_fila"


def _verificar_recusa(codigo):
    from forge.services.mente_canal_execucao import RecusaRegra

    def verificar(self, e):
        raise RecusaRegra(codigo, "recusada")
    return verificar


def test_produtor_sem_video_falha_com_causa(db, repo, settings, ativa, monkeypatch):
    from forge.services.mente_canal import preparar_agente

    monkeypatch.setattr("forge.services.mente_canal_plano.PlanoMente.verificar_tema",
                        _verificar_recusa("familia_repetida"))
    settings = settings.model_copy(update={"mente_canal_videos_por_dia": 1})
    sid = preparar_agente(repo, settings, CANAL, "produtor", None)
    modelo = ModeloRoteirizado(respostas=[
        AIMessage("", tool_calls=[_chamada("verificar_tema", {
            "tema": "Tema", "eixo": "estoicismo", "consultas": ["a b c"]})], usage_metadata=_uso(10, 5)),
        "Não gerei: família repetida.",
    ])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())
    linha = _linha(repo, sid)
    assert linha["estado"] == "falhou" and linha["erro_codigo"] == "sem_video_do_dia"
    assert "familia_repetida" in linha["erro"]
    assert modelo.recebidas[0][1].content.startswith(load_prompt("mente_canal_agente_produtor") + "\n\n")
    nomes = {t["function"]["name"] for t in modelo.ferramentas_ligadas}
    assert "agendar_publicacao" in nomes and "emitir_relatorio" not in nomes


@pytest.mark.parametrize("codigo", [
    "verificacao_vencida", "indicacao_indisponivel", "indicacao_obrigatoria", "indicacao_do_pedido",
    "tema_diferente_da_indicacao", "indicacao_descartada"])
def test_produtor_sem_video_cita_causa_do_quadro(db, repo, settings, ativa, monkeypatch, codigo):
    from forge.services.mente_canal import preparar_agente

    monkeypatch.setattr("forge.services.mente_canal_plano.PlanoMente.gerar_video", _verificar_recusa(codigo))
    settings = settings.model_copy(update={"mente_canal_videos_por_dia": 1})
    sid = preparar_agente(repo, settings, CANAL, "produtor", None)
    pauta = {**PAUTA, "indicacao_id": "a" * 32}
    modelo = ModeloRoteirizado(respostas=[
        AIMessage("", tool_calls=[_chamada("gerar_video", pauta)], usage_metadata=_uso(10, 5)),
        "Não gerei.",
    ])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())
    linha = _linha(repo, sid)
    assert linha["estado"] == "falhou" and linha["erro_codigo"] == "sem_video_do_dia"
    assert codigo in linha["erro"]


def test_sessao_do_estudos_indica_em_modo_indicar(db, repo, settings, ativa):
    from forge.agents.mente_canal_novidade import VereditoNovidade
    from forge.repositories.mente_canal_variedade import FamiliasRepository
    from forge.services.control_plane import ControlPlaneService
    from forge.services.mente_canal import preparar_agente

    # Histórico com a família "trabalho" travada: no modo indicar ela não impede a indicação.
    with db.transaction(immediate=True) as conn:
        _, run = ControlPlaneService.enfileirar(
            conn, tema="t", tese=None, priority=50,
            config_snapshot={"variedade": {"eixo": "estoicismo", "autores": {}}},
            workflow_version=1, git_commit="x", canal_id=CANAL)
        conn.execute("UPDATE runs SET status='completed', created_at=? WHERE id=?",
                     ((datetime.now(UTC) - timedelta(days=1)).isoformat(), run.id))
    FamiliasRepository(db).gravar(CANAL, {run.id: "trabalho"})
    EstudosRepository(db).salvar_video(CANAL, {
        "video_id": "vid00000001", "ref_canal_id": "UC" + "r" * 22, "titulo": "T", "link": "l",
        "publicado_em": "2026-11-01", "duracao_s": 600, "formato": "longo", "views": 1, "likes": 0,
        "comentarios": 0, "tags": [],
    })
    base = _executores_com_acervo()
    executores = type(base)(
        gerar_lote=base.gerar_lote, publicar=base.publicar, cancelar_agendamento=base.cancelar_agendamento,
        buscar_acervo=base.buscar_acervo, julgar_passagens=base.julgar_passagens,
        livros_acervo=base.livros_acervo,
        julgar_novidade=lambda c, h, j: VereditoNovidade(
            eixo="autoconhecimento", familia="trabalho", mesmo_assunto_de=None, motivo="novo"))
    sid = preparar_agente(repo, settings, CANAL, "estudos", DONO)
    modelo = ModeloRoteirizado(respostas=[
        AIMessage("", tool_calls=[_chamada("verificar_tema", {
            "tema": "Trabalho e sentido", "eixo": "autoconhecimento", "consultas": ["meaning of work"]}, "c1")],
            usage_metadata=_uso(10, 5)),
        AIMessage("", tool_calls=[_chamada("indicar_pauta", {
            "tema": "Trabalho e sentido", "origem": "estudo", "videos": ["vid00000001"]}, "c2")],
            usage_metadata=_uso(10, 5)),
        "Estudei e indiquei.",
    ])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores(), executores=executores)
    passos = _linha(repo, sid)["passos"]
    assert [(p["ferramenta"], p["estado"]) for p in passos] == [("verificar_tema", "ok"), ("indicar_pauta", "ok")]
    variedade = passos[0]["saida"]["variedade"]
    assert variedade["modo"] == "indicar" and variedade["trava"] == "familia_repetida"
    ind = IndicacoesRepository(db).obter(CANAL, passos[1]["saida"]["indicacao_id"])
    assert ind["estado"] == "aberta" and ind["origem"] == "estudo" and ind["agente"] == "estudos"
    assert ind["sessao_id"] == sid and ind["familia"] == "trabalho"
    assert "indicacoes" in _contexto_do_ciclo(modelo, "mente_canal_agente_estudos")


def test_produtor_com_meta_cumprida_conclui(db, repo, settings, ativa):
    from forge.services.mente_canal import preparar_agente

    settings = settings.model_copy(update={"mente_canal_videos_por_dia": 1})
    _run_da_mente(db, status="queued")
    sid = preparar_agente(repo, settings, CANAL, "produtor", None)
    executar_sessao(db, settings, CANAL, sid, modelo=ModeloRoteirizado(respostas=["Meta cumprida."]),
                    leitores=_leitores())
    linha = _linha(repo, sid)
    assert linha["estado"] == "concluida" and linha["erro_codigo"] is None
    assert repo.ultimo_relatorio(CANAL) is None


def test_analista_sem_relatorio_falha_e_com_relatorio_conclui(db, repo, settings, ativa):
    from forge.services.mente_canal import preparar_agente

    sid = preparar_agente(repo, settings, CANAL, "analista", None)
    executar_sessao(db, settings, CANAL, sid, modelo=ModeloRoteirizado(respostas=["sem relatório"]),
                    leitores=_leitores())
    assert _linha(repo, sid)["erro_codigo"] == "sem_relatorio"
    sid = preparar_agente(repo, settings, CANAL, "analista", None)
    modelo = ModeloRoteirizado(respostas=[
        AIMessage("", tool_calls=[_chamada("emitir_relatorio", RELATORIO)]),
        AIMessage("", tool_calls=[_chamada("emitir_relatorio", RELATORIO, "c2")]),
        "feito",
    ])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())
    linha = _linha(repo, sid)
    assert linha["estado"] == "concluida"
    assert [p["estado"] for p in linha["passos"]] == ["ok", "recusado"]
    assert linha["passos"][1]["saida"]["recusado"] == "relatorio_ja_emitido"


def test_shorts_com_trabalho_e_nada_feito_falha_sem_short(db, repo, settings, ativa, monkeypatch):
    from forge.services.mente_canal import preparar_agente

    monkeypatch.setattr("forge.services.mente_canal_plano.PlanoMente.trabalho_de_short",
                        lambda self: {"acao": "gerar_lote", "run_id": "r1", "tema": "t"})
    sid = preparar_agente(repo, settings, CANAL, "shorts", None)
    executar_sessao(db, settings, CANAL, sid, modelo=ModeloRoteirizado(respostas=["nada"]),
                    leitores=_leitores())
    linha = _linha(repo, sid)
    assert linha["estado"] == "falhou" and linha["erro_codigo"] == "sem_short"


def test_shorts_julga_pelo_trabalho_visto_no_inicio(db, repo, settings, ativa, monkeypatch):
    # F2-R6: a sessão viu `nada` no início; o trabalho que aparece no meio (o longo do Produtor
    # terminou) não a reprova no fim.
    from forge.services.mente_canal import preparar_agente

    respostas = iter([{"acao": "nada", "motivo": "sem_longo_concluido"},
                      {"acao": "gerar_lote", "run_id": "r1", "tema": "t"}])
    monkeypatch.setattr("forge.services.mente_canal_plano.PlanoMente.trabalho_de_short",
                        lambda self: next(respostas))
    sid = preparar_agente(repo, settings, CANAL, "shorts", None)
    executar_sessao(db, settings, CANAL, sid, modelo=ModeloRoteirizado(respostas=["nada a fazer"]),
                    leitores=_leitores())
    linha = _linha(repo, sid)
    assert linha["estado"] == "concluida" and linha["erro_codigo"] is None


def test_agente_usa_os_proprios_tetos(db, repo, settings, ativa):
    from forge.services.mente_canal import preparar_agente

    # Teto global alto: quem para o Shorts é o teto dele (12 ferramentas).
    settings = settings.model_copy(update={"mente_canal_max_ferramentas": 100})
    sid = preparar_agente(repo, settings, CANAL, "shorts", None)
    modelo = ModeloRoteirizado(respostas=[
        AIMessage("", tool_calls=[_chamada("ler_notas", {}, f"c{i}")], usage_metadata=_uso(10, 5))
        for i in range(14)
    ])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())
    linha = _linha(repo, sid)
    assert linha["estado"] == "orcamento_esgotado" and linha["erro_codigo"] == "ferramentas"
    assert len(linha["passos"]) == 12


def test_conversa_usa_os_tetos_globais(db, repo, settings, ativa):
    settings = settings.model_copy(update={"mente_canal_max_ferramentas": 2})
    sid = preparar_conversa(repo, settings, CANAL, DONO, "oi", None)
    modelo = ModeloRoteirizado(respostas=[
        AIMessage("", tool_calls=[_chamada("ler_notas", {}, f"c{i}")]) for i in range(4)
    ])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores())
    linha = _linha(repo, sid)
    assert linha["erro_codigo"] == "ferramentas" and len(linha["passos"]) == 2


def test_pedido_com_tema_gera_pela_indicacao_na_sessao(db, repo, settings, ativa):
    from forge.services.mente_canal import preparar_pedido_video

    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO contas(id, nome) VALUES (?, ?)", (DONO, DONO))
        conn.execute("INSERT INTO acesso_canais(conta_id, canal_id, titulo) VALUES (?, ?, 't')", (DONO, CANAL))
    sid = preparar_pedido_video(repo, settings, CANAL, DONO, "Tema do pedido")
    modelo = ModeloRoteirizado(respostas=[
        AIMessage("", tool_calls=[_chamada("verificar_tema", {
            "tema": "Tema do pedido", "eixo": "autoconhecimento", "consultas": ["black holes"]}, "c1")],
            usage_metadata=_uso(10, 5)),
        AIMessage("", tool_calls=[_chamada("gerar_video", PAUTA, "c2")], usage_metadata=_uso(10, 5)),
        "Gerei.",
    ])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores(),
                    executores=_executores_com_acervo())
    ind = IndicacoesRepository(db).do_pedido(sid)
    assert ind["estado"] == "usada" and ind["origem"] == "criador" and ind["run_id"]
    assert ind["evidencia"]["pedido"] == "Tema do pedido"


def test_pedido_que_termina_sem_video_fecha_a_indicacao(db, repo, settings, ativa):
    from forge.services.mente_canal import preparar_pedido_video

    sid = preparar_pedido_video(repo, settings, CANAL, DONO, "Tema do pedido")
    modelo = ModeloRoteirizado(respostas=["Não consegui gerar."])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores(),
                    executores=_executores_com_acervo())
    assert _linha(repo, sid)["estado"] == "concluida"
    ind = IndicacoesRepository(db).do_pedido(sid)
    assert ind["estado"] == "reprovada" and ind["motivo_codigo"] == "pedido_sem_video"
    contexto = _contexto_do_ciclo(modelo, "mente_canal_pedido_video")
    assert contexto["pedido"]["indicacao_id"] == ind["id"]


def test_pedido_sem_tema_nao_cria_indicacao_e_usa_o_quadro(db, repo, settings, ativa):
    from forge.services.acervo import Passagem
    from forge.services.mente_canal import preparar_pedido_video

    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO contas(id, nome) VALUES (?, ?)", (DONO, DONO))
        conn.execute("INSERT INTO acesso_canais(conta_id, canal_id, titulo) VALUES (?, ?, 't')", (DONO, CANAL))
    passagens = [Passagem(path=f"l/{i}", book_id=i, book_title=f"L{i}", authors=[f"A{i}"], text="t")
                 for i in range(3)]
    agora = datetime.now(UTC)
    quadro = IndicacoesRepository(db).criar(
        CANAL, origem="estudo", tema="Tema do quadro", evidencia={},
        verificacao={"consultas": ["c"], "livros": [], "autores": {}, "autores_principais": [],
                     "passagens": [p.model_dump() for p in passagens], "verificada_em": agora.isoformat()},
        novidade=None, eixo="autoconhecimento", familia="x", sessao_id=None, agente="estudos", agora=agora)
    sid = preparar_pedido_video(repo, settings, CANAL, DONO, None)
    pauta = {**PAUTA, "tema": "Tema do quadro", "indicacao_id": quadro}
    modelo = ModeloRoteirizado(respostas=[
        AIMessage("", tool_calls=[_chamada("gerar_video", pauta, "c1")], usage_metadata=_uso(10, 5)),
        "Gerei.",
    ])
    executar_sessao(db, settings, CANAL, sid, modelo=modelo, leitores=_leitores(),
                    executores=_executores_com_acervo())
    assert IndicacoesRepository(db).do_pedido(sid) is None
    assert IndicacoesRepository(db).obter(CANAL, quadro)["estado"] == "usada"
    with db.connection() as conn:
        snap = json.loads(conn.execute(
            "SELECT config_snapshot_json FROM runs WHERE canal_id=?", (CANAL,)).fetchone()[0])
    assert snap["mente_canal"] == {"sessao_id": sid, "pedido": True}
    assert _contexto_do_ciclo(modelo, "mente_canal_pedido_video")["pedido"] == {
        "tema": None, "indicacao_id": None}


def test_sessao_vence_as_indicacoes_antigas_no_inicio(db, repo, settings, ativa):
    agora = datetime.now(UTC)
    velha = IndicacoesRepository(db).criar(
        CANAL, origem="estudo", tema="Velha", evidencia={}, verificacao=None, novidade=None, eixo=None,
        familia=None, sessao_id=None, agente="estudos", agora=agora - timedelta(days=31))
    sid = preparar_agente(repo, settings, CANAL, "produtor", DONO)
    executar_sessao(db, settings, CANAL, sid, modelo=ModeloRoteirizado(respostas=["fim"]), leitores=_leitores())
    assert IndicacoesRepository(db).obter(CANAL, velha)["estado"] == "vencida"
