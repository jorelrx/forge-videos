from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import sqlite3

import pytest

from forge.domain.mente_canal import Achado, Relatorio, Uso
from forge.repositories.connection import Database
from forge.repositories.mente_canal import MenteOcupada, MenteRepository, liberar_sessoes_orfas
from forge.repositories.schema import init_db


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path / "f.db")
    init_db(db)
    return db


@pytest.fixture
def repo(db):
    return MenteRepository(db)


def test_uma_sessao_em_andamento_por_canal(repo):
    repo.ativar("UC1", "pessoa")
    repo.abrir_sessao("UC1", "ciclo_manual", "pessoa", "m")
    with pytest.raises(MenteOcupada):
        repo.abrir_sessao("UC1", "conversa", "pessoa", "m")
    repo.abrir_sessao("UC2", "conversa", "pessoa", "m")


def test_orfas_viram_falhou_interrompida(repo, db):
    sid = repo.abrir_sessao("UC1", "ciclo_diario", None, "m")
    assert liberar_sessoes_orfas(db) == 1
    s = repo.sessao("UC1", sid)
    assert s["estado"] == "falhou" and s["erro_codigo"] == "interrompida"
    assert s["terminada_em"]
    repo.abrir_sessao("UC1", "ciclo_manual", None, "m")


def test_fechar_soma_uso_na_conversa_reaberta(repo):
    sid = repo.abrir_sessao("UC1", "conversa", "p", "m")
    repo.fechar_sessao(sid, "concluida", Uso(tokens_entrada=10, tokens_saida=5, custo_usd=0.01, ferramentas=1))
    repo.reabrir_conversa("UC1", sid)
    assert repo.sessao("UC1", sid)["estado"] == "na_fila"
    assert _iniciar(repo, sid, agora=datetime.now(UTC)) == "iniciada"
    assert repo.sessao_em_andamento("UC1")["id"] == sid
    repo.fechar_sessao(sid, "concluida", Uso(tokens_entrada=1, tokens_saida=1, custo_usd=0.02, ferramentas=0))
    s = repo.sessao("UC1", sid)
    assert (s["tokens_entrada"], s["tokens_saida"], s["ferramentas"]) == (11, 6, 1)
    assert s["custo_usd"] == pytest.approx(0.03)


def test_reabrir_regras(repo):
    cid = repo.abrir_sessao("UC1", "ciclo_manual", "p", "m")
    repo.fechar_sessao(cid, "concluida", Uso())
    with pytest.raises(ValueError):
        repo.reabrir_conversa("UC1", cid)
    sid = repo.abrir_sessao("UC1", "conversa", "p", "m")
    with pytest.raises(MenteOcupada):
        repo.reabrir_conversa("UC1", sid)
    repo.fechar_sessao(sid, "concluida", Uso())
    with pytest.raises(KeyError):
        repo.reabrir_conversa("UC2", sid)


def test_custo_none_contamina_total(repo):
    sid = repo.abrir_sessao("UC1", "conversa", "p", "m")
    repo.fechar_sessao(sid, "concluida", Uso(custo_usd=0.01))
    repo.reabrir_conversa("UC1", sid)
    _iniciar(repo, sid, agora=datetime.now(UTC))
    repo.fechar_sessao(sid, "concluida", Uso(custo_usd=None))
    assert repo.sessao("UC1", sid)["custo_usd"] is None


def test_passos_e_mensagens_em_ordem(repo):
    sid = repo.abrir_sessao("UC1", "conversa", "p", "m")
    repo.adicionar_mensagem(sid, "criador", "olá")
    repo.adicionar_mensagem(sid, "mente", "oi ção")
    assert [repo.adicionar_passo(sid, "f", {"a": "é"}, {"r": [1]}, "ok", 5) for _ in range(3)] == [1, 2, 3]
    s = repo.sessao("UC1", sid)
    assert [m["texto"] for m in s["mensagens"]] == ["olá", "oi ção"]
    assert [p["ordem"] for p in s["passos"]] == [1, 2, 3]
    assert s["passos"][0]["entrada"] == {"a": "é"} and s["passos"][0]["saida"] == {"r": [1]}
    assert [m["texto"] for m in repo.mensagens(sid)] == ["olá", "oi ção"]
    assert repo.sessao("UC2", sid) is None


def test_custo_do_dia_respeita_fuso(repo):
    sid = repo.abrir_sessao("UC1", "ciclo_manual", "p", "m")
    # 23:59:59.999999 de 25/11 em São Paulo (UTC-3) e 00:00 de 26/11.
    repo.registrar_gasto(sid, 10, 1, 0.5, quando=datetime(2026, 11, 26, 2, 59, 59, 999999, tzinfo=UTC))
    repo.registrar_gasto(sid, 10, 1, 0.25, quando=datetime(2026, 11, 26, 3, 0, tzinfo=UTC))
    repo.registrar_gasto(sid, 10, 1, 0.125, quando=datetime(2026, 11, 27, 2, 59, 59, tzinfo=UTC))
    repo.registrar_gasto(sid, 10, 1, 1.0, quando=datetime(2026, 11, 27, 3, 0, tzinfo=UTC))
    sp = ZoneInfo("America/Sao_Paulo")
    assert repo.custo_do_dia("UC1", date(2026, 11, 25), sp) == pytest.approx(0.5)
    assert repo.custo_do_dia("UC1", date(2026, 11, 26), sp) == pytest.approx(0.375)
    assert repo.custo_do_dia("UC1", date(2026, 11, 27), sp) == pytest.approx(1.0)
    assert repo.custo_do_dia("UC1", date(2026, 11, 26), ZoneInfo("UTC")) == pytest.approx(0.75)
    assert repo.custo_do_dia("UC2", date(2026, 11, 26), sp) == 0.0


def test_gasto_de_sessao_nunca_fechada_conta_no_dia(repo, db):
    sid = repo.abrir_sessao("UC1", "ciclo_manual", "p", "m")
    repo.registrar_gasto(sid, 1000, 100, 0.2)
    repo.registrar_gasto(sid, 1000, 100, None)  # sem preço: não soma, não zera
    liberar_sessoes_orfas(db)
    hoje = datetime.now(UTC).astimezone(ZoneInfo("America/Sao_Paulo")).date()
    assert repo.custo_do_dia("UC1", hoje, ZoneInfo("America/Sao_Paulo")) == pytest.approx(0.2)
    # O gasto do dia não depende do total gravado na sessão (que fica para exibição).
    assert repo.sessao("UC1", sid)["custo_usd"] == 0.0


def test_gasto_de_sessao_inexistente_keyerror(repo):
    with pytest.raises(KeyError):
        repo.registrar_gasto("nada", 1, 1, 0.1)


def test_ativar_define_dono_e_grava_evento(repo):
    e = repo.ativar("UC1", "pessoa")
    assert e.ativa and not e.pausada and e.dono == "pessoa"
    repo.pausar("UC1", "outra")
    assert repo.estado("UC1").pausada
    repo.retomar("UC1", "pessoa")
    assert not repo.estado("UC1").pausada
    assert [x["acao"] for x in repo.eventos("UC1")] == ["retomar", "pausar", "ativar"]
    assert repo.eventos("UC1")[1]["conta_id"] == "outra"
    assert [x.canal_id for x in repo.ativas()] == ["UC1"]
    assert repo.estado("nada") is None


def test_pausar_mente_inexistente_keyerror(repo):
    with pytest.raises(KeyError):
        repo.pausar("UC9", "p")
    with pytest.raises(KeyError):
        repo.retomar("UC9", "p")


def test_notas_relatorio_ciclo_e_listagem(repo):
    sid = repo.abrir_sessao("UC1", "ciclo_diario", None, "m")
    for i in range(3):
        repo.gravar_nota("UC1", sid, f"n{i}")
    assert [n["texto"] for n in repo.notas("UC1", limite=2)] == ["n2", "n1"]
    assert repo.ultimo_relatorio("UC1") is None
    rel = Relatorio(resumo="r", achados=[Achado(titulo="t", evidencia="e", confianca="baixa", amostra=1)])
    repo.gravar_relatorio("UC1", sid, rel)
    u = repo.ultimo_relatorio("UC1")
    assert u["sessao_id"] == sid and u["relatorio"]["resumo"] == "r"
    repo.fechar_sessao(sid, "concluida", Uso())
    s2 = repo.abrir_sessao("UC1", "conversa", "p", "m")
    lista = repo.sessoes("UC1", None, 10, None)
    assert [x["id"] for x in lista] == [s2, sid] and "mensagens" not in lista[0]
    assert [x["id"] for x in repo.sessoes("UC1", "ciclo_diario", 10, None)] == [sid]
    assert [x["id"] for x in repo.sessoes("UC1", None, 10, lista[0]["iniciada_em"])] in ([sid], [])


def test_integrity_error_alheio_nao_vira_mente_ocupada(repo):
    with pytest.raises(sqlite3.IntegrityError):
        repo.abrir_sessao("UC1", "conversa", "p", None)  # type: ignore[arg-type]
    repo.abrir_sessao("UC1", "conversa", "p", "m")  # canal segue livre


def test_fechar_sessao_ja_fechada_nao_reescreve(repo, db):
    sid = repo.abrir_sessao("UC1", "ciclo_diario", None, "m")
    liberar_sessoes_orfas(db)
    antes = repo.sessao("UC1", sid)
    assert repo.fechar_sessao(sid, "concluida", Uso(tokens_entrada=10, custo_usd=0.5)) is False
    assert repo.sessao("UC1", sid) == antes
    assert antes["estado"] == "falhou" and antes["erro_codigo"] == "interrompida"


def test_fechar_sessao_em_andamento_devolve_true(repo):
    sid = repo.abrir_sessao("UC1", "ciclo_diario", None, "m")
    assert repo.fechar_sessao(sid, "concluida", Uso()) is True
    assert repo.sessao("UC1", sid)["estado"] == "concluida"


def test_sessao_em_andamento_so_id_e_tipo(repo):
    assert repo.sessao_em_andamento("UC1") is None
    sid = repo.abrir_sessao("UC1", "conversa", "p", "m")
    repo.adicionar_mensagem(sid, "criador", "olá")
    assert repo.sessao_em_andamento("UC1") == {"id": sid, "tipo": "conversa"}


def test_eventos_sem_check_na_acao(db):
    # As Fases 3-4 gravam decisões do criador no mesmo log; um CHECK exigiria
    # reconstruir a tabela. A validação fica no tipo do repositório.
    with db.transaction(immediate=True) as conn:
        conn.execute(
            "INSERT INTO mente_canal_eventos (canal_id, conta_id, acao, criado_em) "
            "VALUES ('UC1', 'p', 'aprovar_plano', '2026-11-26T00:00:00+00:00')"
        )
    assert [e["acao"] for e in MenteRepository(db).eventos("UC1")] == ["aprovar_plano"]


def test_evento_com_acao_desconhecida_recusado_no_repositorio(repo, db):
    with pytest.raises(ValueError):
        with db.transaction(immediate=True) as conn:
            MenteRepository._evento(conn, "UC1", "p", "apagar_tudo")  # type: ignore[arg-type]
    assert repo.eventos("UC1") == []


def test_abrir_sessao_grava_provider_e_preco_e_resumo_devolve(repo):
    sid = repo.abrir_sessao("UC1", "conversa", "p", "m", provider="openai", preco=(1.5, 6.0))
    s = repo.sessao_resumo("UC1", sid)
    assert (s["provider"], s["preco_entrada_usd_mtok"], s["preco_saida_usd_mtok"]) == ("openai", 1.5, 6.0)


def test_abrir_sessao_sem_provider_fica_nulo(repo):
    sid = repo.abrir_sessao("UC1", "conversa", "p", "m")
    s = repo.sessao_resumo("UC1", sid)
    assert (s["provider"], s["preco_entrada_usd_mtok"]) == (None, None)


# --- fila de sessões e agentes (v23) ------------------------------------

from forge.domain.mente_canal_agentes import AGENTES  # noqa: E402
from forge.repositories.mente_canal import _viola_uma_ativa  # noqa: E402

SP = ZoneInfo("America/Sao_Paulo")
AGORA = datetime(2026, 12, 7, 13, 0, tzinfo=UTC)  # 10:00 em São Paulo
HOJE = date(2026, 12, 7)


def _fila(repo, tipo, canal="UC1", agora=AGORA):
    return repo.enfileirar_sessao(canal, tipo, "p", "m", agora=agora)[0]


def _iniciar(repo, sid, canal="UC1", hoje=HOJE, agora=AGORA):
    return repo.iniciar_sessao(canal, sid, hoje=hoje, fuso=SP, agora=agora)


def test_enfileirar_com_sessao_em_andamento_fica_na_fila(repo):
    outra = repo.abrir_sessao("UC1", "ciclo_diario", None, "m")
    sid, nova = repo.enfileirar_sessao(
        "UC1", "conversa", "p", "m", provider="openai", preco=(1.5, 6.0), agora=AGORA
    )
    assert nova
    s = repo.sessao("UC1", sid)
    assert s["estado"] == "na_fila" and s["prioridade"] == 0 and s["ordem_fila"] == 1
    assert s["enfileirada_em"] == s["iniciada_em"] == "2026-12-07T13:00:00.000000+00:00"
    assert (s["provider"], s["preco_entrada_usd_mtok"], s["preco_saida_usd_mtok"]) == ("openai", 1.5, 6.0)
    assert repo.lugar_na_fila("UC1", sid) == {
        "estado": "na_fila", "posicao": 1, "rodando": {"id": outra, "tipo": "ciclo_diario"},
    }
    assert repo.lugar_na_fila("UC1", outra) == {
        "estado": "em_andamento", "posicao": None, "rodando": {"id": outra, "tipo": "ciclo_diario"},
    }
    assert repo.lugar_na_fila("UC1", "nada") == {"estado": None, "posicao": None, "rodando": {"id": outra, "tipo": "ciclo_diario"}}


def test_enfileirar_mesmo_agente_devolve_a_existente(repo):
    a, nova = repo.enfileirar_sessao("UC1", "produtor", "p", "m", agora=AGORA)
    assert nova and repo.sessao("UC1", a)["prioridade"] == 1
    assert repo.enfileirar_sessao("UC1", "produtor", "p", "m", agora=AGORA) == (a, False)
    assert _iniciar(repo, a) == "iniciada"
    assert repo.enfileirar_sessao("UC1", "produtor", "p", "m", agora=AGORA) == (a, False)
    # Outro canal e outro agente não colidem.
    assert repo.enfileirar_sessao("UC2", "produtor", "p", "m", agora=AGORA)[1]
    assert repo.enfileirar_sessao("UC1", "estudos", "p", "m", agora=AGORA)[1]
    # Pedido do criador não tem dedupe.
    p1, n1 = repo.enfileirar_sessao("UC1", "pedido_video", "p", "m", agora=AGORA)
    p2, n2 = repo.enfileirar_sessao("UC1", "pedido_video", "p", "m", agora=AGORA)
    assert n1 and n2 and p1 != p2
    # Fechada a rodada, o agente volta a entrar.
    repo.fechar_sessao(a, "concluida", Uso())
    b, nova = repo.enfileirar_sessao("UC1", "produtor", "p", "m", agora=AGORA)
    assert nova and b != a


def test_enfileirar_expira_rodada_de_ontem_presa_na_fila(repo):
    # Rodada de ontem presa atrás de uma conversa longa: o agendador de hoje não pode receber
    # a de ontem de volta (ela expiraria na promoção e o agente perderia o dia).
    ontem = datetime(2026, 12, 6, 13, 0, tzinfo=UTC)
    conversa = repo.abrir_sessao("UC1", "conversa", "p", "m")
    velha = _fila(repo, "produtor", agora=ontem)
    nova, criada = repo.enfileirar_sessao("UC1", "produtor", "p", "m", agora=AGORA, fuso=SP)
    assert criada and nova != velha
    v = repo.sessao("UC1", velha)
    assert (v["estado"], v["erro_codigo"]) == ("expirada", "dia_vencido")
    assert v["terminada_em"] == "2026-12-07T13:00:00.000000+00:00"
    assert repo.sessao("UC1", nova)["estado"] == "na_fila"
    assert repo.sessao("UC1", conversa)["estado"] == "em_andamento"
    # Sem fuso, comportamento de antes: a existente volta.
    assert repo.enfileirar_sessao("UC1", "produtor", "p", "m", agora=AGORA) == (nova, False)
    # A de hoje, com fuso, também volta.
    assert repo.enfileirar_sessao("UC1", "produtor", "p", "m", agora=AGORA, fuso=SP) == (nova, False)


def test_enfileirar_com_fuso_nao_expira_rodada_em_andamento_de_ontem(repo):
    ontem = datetime(2026, 12, 6, 13, 0, tzinfo=UTC)
    a = _fila(repo, "produtor", agora=ontem)
    assert _iniciar(repo, a, hoje=date(2026, 12, 6), agora=ontem) == "iniciada"
    assert repo.enfileirar_sessao("UC1", "produtor", "p", "m", agora=AGORA, fuso=SP) == (a, False)


def test_violacao_de_agente_nao_vira_mente_ocupada(repo, db):
    _fila(repo, "produtor")
    with db.transaction(immediate=True) as conn:
        with pytest.raises(sqlite3.IntegrityError) as agente:
            conn.execute(
                "INSERT INTO mente_canal_sessoes (id, canal_id, tipo, estado, modelo, iniciada_em) "
                "VALUES ('x', 'UC1', 'produtor', 'na_fila', 'm', 't')"
            )
    assert "mente_canal_sessoes.tipo" in str(agente.value)
    assert not _viola_uma_ativa(agente.value)
    # Atalho dos testes: abrir o mesmo agente com a rodada na fila não é "Mente ocupada".
    with pytest.raises(sqlite3.IntegrityError):
        repo.abrir_sessao("UC1", "produtor", None, "m")
    repo.abrir_sessao("UC1", "conversa", "p", "m")
    with db.transaction(immediate=True) as conn:
        with pytest.raises(sqlite3.IntegrityError) as ativa:
            conn.execute(
                "INSERT INTO mente_canal_sessoes (id, canal_id, tipo, estado, modelo, iniciada_em) "
                "VALUES ('y', 'UC1', 'conversa', 'em_andamento', 'm', 't')"
            )
    assert _viola_uma_ativa(ativa.value)
    with pytest.raises(MenteOcupada):
        repo.abrir_sessao("UC1", "conversa", "p", "m")


def test_criador_passa_a_frente_de_agente_nao_iniciado(repo):
    p = _fila(repo, "produtor")
    e = _fila(repo, "estudos")
    c = _fila(repo, "conversa")
    assert repo.fila("UC1") == {
        "rodando": None,
        "na_fila": [
            {"id": c, "tipo": "conversa", "posicao": 1},
            {"id": p, "tipo": "produtor", "posicao": 2},
            {"id": e, "tipo": "estudos", "posicao": 3},
        ],
    }
    assert repo.lugar_na_fila("UC1", e)["posicao"] == 3
    assert repo.proxima_da_fila("UC1", hoje=HOJE, fuso=SP) == c
    assert repo.fila("UC2") == {"rodando": None, "na_fila": []}


def test_iniciar_so_a_cabeca_e_so_sem_outra_em_andamento(repo):
    outra = repo.abrir_sessao("UC1", "ciclo_manual", None, "m")
    p = _fila(repo, "produtor")
    e = _fila(repo, "estudos")
    assert _iniciar(repo, p) == "aguarda"
    assert repo.proxima_da_fila("UC1", hoje=HOJE, fuso=SP) is None
    repo.fechar_sessao(outra, "concluida", Uso())
    assert _iniciar(repo, e) == "aguarda"
    assert repo.sessao("UC1", e)["estado"] == "na_fila"
    depois = datetime(2026, 12, 7, 13, 5, tzinfo=UTC)
    assert _iniciar(repo, p, agora=depois) == "iniciada"
    s = repo.sessao("UC1", p)
    assert s["estado"] == "em_andamento" and s["iniciada_em"] == "2026-12-07T13:05:00.000000+00:00"
    assert s["enfileirada_em"] == "2026-12-07T13:00:00.000000+00:00"
    assert repo.fila("UC1")["rodando"] == {"id": p, "tipo": "produtor"}
    assert _iniciar(repo, e) == "aguarda"
    repo.fechar_sessao(p, "concluida", Uso())
    assert repo.proxima_da_fila("UC1", hoje=HOJE, fuso=SP) == e
    assert _iniciar(repo, "nada") == "ausente"
    assert _iniciar(repo, p) == "ausente"  # já fechada: nada a iniciar
    assert _iniciar(repo, e, canal="UC2") == "ausente"


def test_agente_de_ontem_expira_na_promocao(repo):
    ontem = datetime(2026, 12, 7, 2, 59, tzinfo=UTC)  # 23:59 de 06/12 em São Paulo
    meia_noite = datetime(2026, 12, 7, 3, 0, tzinfo=UTC)  # 00:00 de 07/12
    p = _fila(repo, "produtor", agora=ontem)
    c = _fila(repo, "conversa", agora=ontem)
    assert _iniciar(repo, c) == "iniciada"  # conversa nunca expira
    repo.fechar_sessao(c, "concluida", Uso())
    assert _iniciar(repo, p) == "expirada"
    s = repo.sessao("UC1", p)
    assert (s["estado"], s["erro_codigo"]) == ("expirada", "dia_vencido") and s["terminada_em"]
    assert _iniciar(repo, p) == "expirada"
    # Na fronteira do dia local não expira.
    e = _fila(repo, "estudos", agora=meia_noite)
    assert _iniciar(repo, e) == "iniciada"
    repo.fechar_sessao(e, "concluida", Uso())
    # A próxima da fila também expira as cabeças vencidas e devolve a primeira válida.
    sh = _fila(repo, "shorts", agora=ontem)
    an = _fila(repo, "analista")
    assert repo.proxima_da_fila("UC1", hoje=HOJE, fuso=SP) == an
    assert repo.sessao("UC1", sh)["erro_codigo"] == "dia_vencido"
    assert repo.lugar_na_fila("UC1", an)["posicao"] == 1


def test_pausar_expira_agentes_e_mantem_conversa(repo):
    repo.ativar("UC1", "p")
    p = _fila(repo, "produtor")
    c = _fila(repo, "conversa")
    pv = _fila(repo, "pedido_video")
    repo.pausar("UC1", "p")
    s = repo.sessao("UC1", p)
    assert (s["estado"], s["erro_codigo"]) == ("expirada", "mente_pausada") and s["terminada_em"]
    assert repo.sessao("UC1", c)["estado"] == "na_fila"
    assert repo.sessao("UC1", pv)["estado"] == "na_fila"
    assert repo.eventos("UC1")[0]["acao"] == "pausar"
    # Agente que entra com a Mente pausada expira quando chega a vez dele.
    e = _fila(repo, "estudos")
    assert _iniciar(repo, c) == "iniciada"
    repo.fechar_sessao(c, "concluida", Uso())
    assert _iniciar(repo, pv) == "iniciada"
    repo.fechar_sessao(pv, "concluida", Uso())
    assert _iniciar(repo, e) == "expirada"
    assert repo.sessao("UC1", e)["erro_codigo"] == "mente_pausada"
    # Retomar não expira nada.
    a = _fila(repo, "analista")
    repo.retomar("UC1", "p")
    assert _iniciar(repo, a) == "iniciada"


def test_desligar_agente_expira_a_rodada_dele(repo):
    repo.ativar("UC1", "p")
    e = _fila(repo, "estudos")
    p = _fila(repo, "produtor")
    pv = _fila(repo, "pedido_video")
    repo.ligar_agente("UC1", "estudos", False, "pessoa")
    s = repo.sessao("UC1", e)
    assert (s["estado"], s["erro_codigo"]) == ("expirada", "agente_desligado")
    assert repo.sessao("UC1", p)["estado"] == "na_fila"
    ev = repo.eventos("UC1")[0]
    assert (ev["acao"], ev["detalhe"], ev["conta_id"]) == ("agente_desligado", "estudos", "pessoa")
    assert repo.agentes("UC1")["estudos"] == {"ligado": False, "ultimo_dia": None}
    # Desligar o Produtor não expira o pedido do criador.
    repo.ligar_agente("UC1", "produtor", False, "pessoa")
    assert repo.sessao("UC1", p)["erro_codigo"] == "agente_desligado"
    assert repo.sessao("UC1", pv)["estado"] == "na_fila"
    # "Rodar agora" de agente desligado vale: não expira na promoção.
    e2 = _fila(repo, "estudos")
    assert _iniciar(repo, pv) == "iniciada"
    repo.fechar_sessao(pv, "concluida", Uso())
    assert _iniciar(repo, e2) == "iniciada"
    repo.ligar_agente("UC1", "estudos", True, "pessoa")
    assert repo.eventos("UC1")[0]["acao"] == "agente_ligado"
    assert repo.agentes("UC1")["estudos"]["ligado"] is True
    assert repo.sessao("UC1", e2)["estado"] == "em_andamento"  # desligar só expira a fila
    with pytest.raises(KeyError):
        repo.ligar_agente("UC9", "estudos", False, "pessoa")
    with pytest.raises(ValueError):
        repo.ligar_agente("UC1", "nada", False, "pessoa")  # type: ignore[arg-type]


def test_agentes_sem_linha_sao_ligados(repo):
    assert repo.agentes("UC1") == {a: {"ligado": True, "ultimo_dia": None} for a in AGENTES}
    assert list(repo.agentes("UC1")) == list(AGENTES)


def test_marcar_agente_upsert(repo):
    repo.ativar("UC1", "p")
    repo.marcar_agente("UC1", "produtor", date(2026, 12, 6))
    repo.marcar_agente("UC1", "produtor", date(2026, 12, 7))
    assert repo.agentes("UC1")["produtor"] == {"ligado": True, "ultimo_dia": date(2026, 12, 7)}
    repo.ligar_agente("UC1", "produtor", False, "p")
    assert repo.agentes("UC1")["produtor"] == {"ligado": False, "ultimo_dia": date(2026, 12, 7)}
    repo.marcar_agente("UC1", "produtor", date(2026, 12, 8))
    assert repo.agentes("UC1")["produtor"] == {"ligado": False, "ultimo_dia": date(2026, 12, 8)}
    assert repo.agentes("UC1")["shorts"] == {"ligado": True, "ultimo_dia": None}
    assert repo.agentes("UC2")["produtor"] == {"ligado": True, "ultimo_dia": None}


def test_notas_do_agente_incluem_legadas(repo):
    sp_ = _fila(repo, "produtor")
    se = _fila(repo, "estudos")
    spv = _fila(repo, "pedido_video")
    sconv = _fila(repo, "conversa")
    sc = repo.abrir_sessao("UC1", "ciclo_diario", None, "m")
    repo.gravar_nota("UC1", sp_, "prod")
    repo.gravar_nota("UC1", se, "est")
    repo.gravar_nota("UC1", sc, "ciclo")
    repo.gravar_nota("UC1", None, "sem")  # type: ignore[arg-type]
    repo.gravar_nota("UC1", spv, "pedido")
    repo.gravar_nota("UC1", sconv, "conversa")
    repo.gravar_nota("UC2", None, "outro canal")  # type: ignore[arg-type]
    produtor = repo.notas("UC1", tipos={"produtor", "pedido_video"})
    assert [n["texto"] for n in produtor] == ["pedido", "sem", "ciclo", "prod"]
    todas = repo.notas("UC1")
    assert [n["texto"] for n in todas] == ["conversa", "pedido", "sem", "ciclo", "est", "prod"]
    assert all(set(n) == {"sessao_id", "texto", "criada_em"} for n in todas)
    com = {n["texto"]: n["agente"] for n in repo.notas("UC1", com_agente=True)}
    assert com == {
        "conversa": None, "pedido": "produtor", "sem": None, "ciclo": None,
        "est": "estudos", "prod": "produtor",
    }
    assert [n["texto"] for n in repo.notas("UC1", 2, tipos={"estudos"})] == ["sem", "ciclo"]
    assert [n["texto"] for n in repo.notas("UC1", tipos=set())] == ["sem", "ciclo"]


def test_fechar_grava_resultado_curto(repo):
    sid = repo.abrir_sessao("UC1", "conversa", "p", "m")
    repo.adicionar_mensagem(sid, "mente", "primeira")
    repo.adicionar_mensagem(sid, "mente", "  " + "a" * 500 + "  ")
    repo.adicionar_mensagem(sid, "criador", "depois")
    repo.fechar_sessao(sid, "concluida", Uso())
    assert repo.sessao("UC1", sid)["resultado"] == "a" * 300
    vazia = repo.abrir_sessao("UC1", "conversa", "p", "m")
    repo.adicionar_mensagem(vazia, "criador", "só o criador")
    repo.fechar_sessao(vazia, "concluida", Uso())
    assert repo.sessao("UC1", vazia)["resultado"] is None
    branca = repo.abrir_sessao("UC1", "conversa", "p", "m")
    repo.adicionar_mensagem(branca, "mente", "   ")
    repo.fechar_sessao(branca, "concluida", Uso())
    assert repo.sessao("UC1", branca)["resultado"] is None


def test_canais_com_fila(repo):
    assert repo.canais_com_fila() == []
    _fila(repo, "produtor", canal="UC2")
    _fila(repo, "conversa", canal="UC1")
    _fila(repo, "estudos", canal="UC1")
    repo.abrir_sessao("UC3", "conversa", "p", "m")
    assert repo.canais_com_fila() == ["UC1", "UC2"]


def test_sessoes_do_dia_no_fuso(repo, db):
    a = _fila(repo, "produtor", agora=datetime(2026, 12, 7, 2, 59, 59, 999999, tzinfo=UTC))
    b = _fila(repo, "estudos", agora=datetime(2026, 12, 7, 3, 0, tzinfo=UTC))
    velha = repo.abrir_sessao("UC1", "ciclo_diario", None, "m")
    with db.transaction(immediate=True) as conn:
        conn.execute(
            "UPDATE mente_canal_sessoes SET enfileirada_em=NULL, iniciada_em=? WHERE id=?",
            ("2026-12-07T12:00:00+00:00", velha),
        )
    repo.adicionar_mensagem(velha, "mente", "feito")
    repo.fechar_sessao(velha, "concluida", Uso())
    _fila(repo, "produtor", canal="UC2")
    dia = repo.sessoes_do_dia("UC1", date(2026, 12, 7), SP)
    assert [s["id"] for s in dia] == [b, velha]
    assert {"tipo", "estado", "erro_codigo", "resultado", "iniciada_em", "terminada_em"} <= set(dia[0])
    assert (dia[1]["tipo"], dia[1]["estado"], dia[1]["resultado"]) == ("ciclo_diario", "concluida", "feito")
    assert [s["id"] for s in repo.sessoes_do_dia("UC1", date(2026, 12, 6), SP)] == [a]
    assert [s["id"] for s in repo.sessoes_do_dia("UC1", date(2026, 12, 7), ZoneInfo("UTC"))] == [a, b, velha]


def test_reabrir_conversa_fechada_volta_para_a_fila(repo):
    c = _fila(repo, "conversa")
    assert _iniciar(repo, c) == "iniciada"
    with pytest.raises(MenteOcupada):  # em andamento: o painel já trava o envio
        repo.reabrir_conversa("UC1", c, mensagem="De novo?")
    assert [m["texto"] for m in repo.mensagens(c)] == []
    repo.fechar_sessao(c, "falhou", Uso(), "erro_modelo", "x")
    p = _fila(repo, "produtor")
    depois = datetime(2026, 12, 7, 14, 0, tzinfo=UTC)
    repo.reabrir_conversa("UC1", c, agora=depois, mensagem="De novo?")
    s = repo.sessao("UC1", c)
    assert (s["estado"], s["prioridade"], s["erro_codigo"], s["erro"], s["terminada_em"]) == (
        "na_fila", 0, None, None, None,
    )
    assert s["ordem_fila"] > repo.sessao("UC1", p)["ordem_fila"]
    assert s["enfileirada_em"] == "2026-12-07T14:00:00.000000+00:00"
    assert [m["texto"] for m in s["mensagens"]] == ["De novo?"]
    assert [x["id"] for x in repo.fila("UC1")["na_fila"]] == [c, p]  # criador passa à frente


def test_reabrir_conversa_na_fila_so_ganha_a_mensagem(repo):
    c = _fila(repo, "conversa")
    antes = repo.sessao("UC1", c)
    repo.reabrir_conversa("UC1", c, agora=datetime(2026, 12, 7, 15, 0, tzinfo=UTC), mensagem="E mais?")
    s = repo.sessao("UC1", c)
    assert (s["estado"], s["ordem_fila"], s["enfileirada_em"]) == (
        "na_fila", antes["ordem_fila"], antes["enfileirada_em"],
    )
    assert [m["texto"] for m in s["mensagens"]] == ["E mais?"]


def test_enfileirar_grava_a_primeira_mensagem_na_mesma_transacao(repo):
    sid, _ = repo.enfileirar_sessao("UC1", "pedido_video", "p", "m", agora=AGORA, mensagem="Pedido de vídeo: X")
    assert [(m["papel"], m["texto"]) for m in repo.mensagens(sid)] == [("criador", "Pedido de vídeo: X")]
    a, _ = repo.enfileirar_sessao("UC1", "produtor", "p", "m", agora=AGORA)
    # Agente repetido devolve a existente e não ganha mensagem.
    assert repo.enfileirar_sessao("UC1", "produtor", "p", "m", agora=AGORA, mensagem="x") == (a, False)
    assert repo.mensagens(a) == []


def test_expirar_na_promocao_usa_o_agora_dela(repo):
    ontem = datetime(2026, 12, 6, 13, 0, tzinfo=UTC)
    p = _fila(repo, "produtor", agora=ontem)
    depois = datetime(2026, 12, 7, 13, 7, tzinfo=UTC)
    assert _iniciar(repo, p, agora=depois) == "expirada"
    assert repo.sessao("UC1", p)["terminada_em"] == "2026-12-07T13:07:00.000000+00:00"


def test_instante_ilegivel_na_cabeca_expira_sem_travar_a_fila(repo, db):
    from structlog.testing import capture_logs

    p = _fila(repo, "produtor")
    e = _fila(repo, "estudos")
    with db.transaction(immediate=True) as conn:
        conn.execute(
            "UPDATE mente_canal_sessoes SET enfileirada_em='lixo', iniciada_em='lixo' WHERE id=?", (p,)
        )
    with capture_logs() as logs:
        assert repo.proxima_da_fila("UC1", hoje=HOJE, fuso=SP) == e
    s = repo.sessao("UC1", p)
    assert (s["estado"], s["erro_codigo"]) == ("expirada", "dia_vencido")
    assert [x["sessao_id"] for x in logs if x["event"] == "mente_canal_fila_instante_ilegivel"] == [p]
    # Conversa com instante ilegível nunca expira: o criador pediu.
    c = _fila(repo, "conversa")
    with db.transaction(immediate=True) as conn:
        conn.execute("UPDATE mente_canal_sessoes SET enfileirada_em='lixo' WHERE id=?", (c,))
    assert repo.proxima_da_fila("UC1", hoje=HOJE, fuso=SP) == c
    assert _iniciar(repo, c) == "iniciada"


def test_proxima_da_fila_grava_o_agora_recebido_na_expiracao(repo):
    ontem = datetime(2026, 12, 6, 13, 0, tzinfo=UTC)
    velha = _fila(repo, "produtor", agora=ontem)
    e = _fila(repo, "estudos")
    assert repo.proxima_da_fila("UC1", hoje=HOJE, fuso=SP, agora=AGORA) == e
    v = repo.sessao("UC1", velha)
    assert (v["estado"], v["terminada_em"]) == ("expirada", "2026-12-07T13:00:00.000000+00:00")


def test_agenda_nasce_desligada_e_reativar_nao_liga(repo, db):
    from forge.repositories.mente_canal_agenda import AgendaRepository

    repo.ativar("UC1", "pessoa")
    assert repo.estado("UC1").agenda_ligada is False
    AgendaRepository(db).ligar("UC1", True, "pessoa")
    repo.pausar("UC1", "pessoa")
    repo.retomar("UC1", "pessoa")
    repo.ativar("UC1", "pessoa")
    assert repo.estado("UC1").agenda_ligada is True
    repo.ativar("UC2", "pessoa")
    repo.ativar("UC2", "pessoa")
    assert repo.estado("UC2").agenda_ligada is False
