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
    repo.ativar("UC1", "p")
    repo.marcar_ciclo_diario("UC1", date(2026, 11, 26))
    assert repo.estado("UC1").ultimo_ciclo_diario == date(2026, 11, 26)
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
