from __future__ import annotations

from datetime import UTC, date, datetime

from forge.domain.atividade import Marco
from forge.services.atividades import registrar
from forge.services.control_plane import ControlPlaneService


def _marco(db, tipo, ident, quando, canal="UC1", **k):
    assert registrar(db, Marco(tipo, ident, canal, "Marco " + ident, quando, **k))


def _t(dia=4, hora=12, minuto=0):
    return datetime(2026, 12, dia, hora, minuto, tzinfo=UTC)


def _ids(resposta):
    return [i["chave"].split(":")[-1] for i in resposta.json()["itens"]]


def test_lista_devolve_os_marcos_do_canal_em_ordem(client, services):
    db = services.commands.db
    _marco(db, "mente.ativada", "a", _t(hora=10), ator="criador", detalhe={"texto": "x", "notas": ["n"]})
    _marco(db, "decisao.aprovada", "b", _t(hora=11), run_id="r1", fluxo_id="padrao", estado="ok")
    r = client.get("/api/canais/UC1/atividades")
    assert r.status_code == 200
    corpo = r.json()
    assert _ids(r) == ["b", "a"]
    assert corpo["proximo"] is None
    item = corpo["itens"][1]
    assert item["tipo"] == "mente.ativada" and item["categoria"] == "mente" and item["ator"] == "criador"
    assert item["detalhe"] == {"texto": "x", "notas": ["n"]}
    assert item["ocorrido_em"] == "2026-12-04T10:00:00.000000+00:00"
    assert item["origem"] == "ao_vivo"
    assert corpo["itens"][0]["run_id"] == "r1" and corpo["itens"][0]["fluxo_id"] == "padrao"


def test_paginacao_antes_e_proximo(client, services):
    for n, ident in enumerate("abcde"):
        _marco(services.commands.db, "mente.ativada", ident, _t(hora=10 + n))
    vistos = []
    r = client.get("/api/canais/UC1/atividades?limite=2")
    vistos += _ids(r)
    assert r.json()["proximo"] == r.json()["itens"][-1]["id"]
    r = client.get(f"/api/canais/UC1/atividades?limite=2&antes={r.json()['proximo']}")
    vistos += _ids(r)
    assert r.json()["proximo"] is not None
    r = client.get(f"/api/canais/UC1/atividades?limite=2&antes={r.json()['proximo']}")
    vistos += _ids(r)
    assert vistos == ["e", "d", "c", "b", "a"]
    assert r.json()["proximo"] is None


def test_depois_traz_so_o_que_chegou(client, services):
    db = services.commands.db
    for n, ident in enumerate("abcde"):
        _marco(db, "mente.ativada", ident, _t(hora=10 + n))
    todos = client.get("/api/canais/UC1/atividades").json()["itens"]
    id_c = next(i["id"] for i in todos if i["chave"].endswith(":c"))
    r = client.get(f"/api/canais/UC1/atividades?depois={id_c}")
    assert _ids(r) == ["e", "d"] and r.json()["proximo"] is None
    # mais que o limite desde a última sondagem: vêm os mais antigos, nada se perde
    r = client.get("/api/canais/UC1/atividades?depois=0&limite=2")
    assert _ids(r) == ["b", "a"] and r.json()["proximo"] is None
    maior = max(i["id"] for i in r.json()["itens"])
    r = client.get(f"/api/canais/UC1/atividades?depois={maior}&limite=2")
    assert _ids(r) == ["d", "c"]
    assert client.get("/api/canais/UC1/atividades?depois=99999").json() == {"itens": [], "proximo": None}


def test_antes_e_depois_juntos_da_422(client):
    r = client.get("/api/canais/UC1/atividades?antes=3&depois=1")
    assert r.status_code == 422


def test_filtros_categoria_repetida_ator_e_periodo(client, services):
    db = services.commands.db
    _marco(db, "mente.ativada", "m", _t(dia=4), ator="mente")
    _marco(db, "fluxo.criado", "f", _t(dia=5), ator="criador")
    _marco(db, "licao.registrada", "l", _t(dia=6), ator="mente")
    _marco(db, "decisao.criada", "d", _t(dia=7), ator="mente")
    assert _ids(client.get("/api/canais/UC1/atividades?categoria=fluxo&categoria=estudo")) == ["l", "f"]
    assert _ids(client.get("/api/canais/UC1/atividades?ator=mente&categoria=estudo")) == ["l"]
    assert _ids(client.get("/api/canais/UC1/atividades?ator=criador")) == ["f"]
    assert _ids(client.get("/api/canais/UC1/atividades?de=2026-12-05&ate=2026-12-06")) == ["l", "f"]
    assert client.get("/api/canais/UC1/atividades?categoria=nada").status_code == 422
    assert client.get("/api/canais/UC1/atividades?ator=nada").status_code == 422
    assert client.get("/api/canais/UC1/atividades?de=ontem").status_code == 422


def test_depois_combinado_com_categoria_e_ator_continua_filtrando(client, services):
    db = services.commands.db
    _marco(db, "mente.ativada", "base", _t(hora=9), ator="mente")
    _marco(db, "mente.ativada", "m", _t(hora=10), ator="mente")
    _marco(db, "mente.ativada", "c", _t(hora=11), ator="criador")
    _marco(db, "fluxo.criado", "f", _t(hora=12), ator="mente")
    base = next(i["id"] for i in client.get("/api/canais/UC1/atividades").json()["itens"] if i["chave"].endswith(":base"))
    assert _ids(client.get(f"/api/canais/UC1/atividades?depois={base}")) == ["f", "c", "m"]
    assert _ids(client.get(f"/api/canais/UC1/atividades?depois={base}&categoria=mente")) == ["c", "m"]
    assert _ids(client.get(f"/api/canais/UC1/atividades?depois={base}&ator=mente")) == ["f", "m"]
    assert _ids(client.get(f"/api/canais/UC1/atividades?depois={base}&categoria=mente&ator=mente")) == ["m"]


def test_periodo_usa_o_dia_local(client, services):
    # 02:30Z de 05/12 = 23:30 de 04/12 em São Paulo
    _marco(services.commands.db, "mente.ativada", "x", datetime(2026, 12, 5, 2, 30, tzinfo=UTC))
    assert _ids(client.get("/api/canais/UC1/atividades?de=2026-12-04&ate=2026-12-04")) == ["x"]
    assert _ids(client.get("/api/canais/UC1/atividades?de=2026-12-05&ate=2026-12-05")) == []
    assert _ids(client.get("/api/canais/UC1/atividades?de=2026-12-05")) == []
    assert _ids(client.get("/api/canais/UC1/atividades?ate=2026-12-04")) == ["x"]


def test_outro_canal_nao_aparece_e_sem_acesso_e_404(client, services):
    db = services.commands.db
    _marco(db, "mente.ativada", "meu", _t(), canal="UC1")
    _marco(db, "mente.ativada", "alheio", _t(), canal="UC2")
    assert _ids(client.get("/api/canais/UC1/atividades")) == ["meu"]
    assert client.get("/api/canais/UC2/atividades").status_code == 404
    assert client.get("/api/canais/UC2/atividades/resumo?de=2026-12-01&ate=2026-12-02").status_code == 404


def test_limite_acima_de_200_da_422(client):
    assert client.get("/api/canais/UC1/atividades?limite=201").status_code == 422
    assert client.get("/api/canais/UC1/atividades?limite=0").status_code == 422
    assert client.get("/api/canais/UC1/atividades?limite=200").status_code == 200


def test_resumo_por_dia_local_com_dias_vazios(client, services):
    db = services.commands.db
    _marco(db, "video.criado", "a", datetime(2026, 12, 5, 2, 30, tzinfo=UTC))  # 04/12 local
    _marco(db, "video.criado", "b", datetime(2026, 12, 4, 15, 0, tzinfo=UTC))  # 04/12 local
    _marco(db, "decisao.aprovada", "c", datetime(2026, 12, 4, 16, 0, tzinfo=UTC))
    _marco(db, "video.criado", "d", datetime(2026, 12, 6, 12, 0, tzinfo=UTC))  # 06/12 local
    _marco(db, "video.criado", "z", datetime(2026, 12, 6, 12, 0, tzinfo=UTC), canal="UC2")
    r = client.get("/api/canais/UC1/atividades/resumo?de=2026-12-03&ate=2026-12-06")
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["fuso"] == "America/Sao_Paulo"
    assert [d["dia"] for d in corpo["dias"]] == ["2026-12-03", "2026-12-04", "2026-12-05", "2026-12-06"]
    vazio = {"tipos": {}, "videos": {"concluidos": 0, "falhas": 0}}
    assert {k: v for k, v in corpo["dias"][0].items() if k != "dia"} == vazio
    assert corpo["dias"][1]["tipos"] == {"video.criado": 2, "decisao.aprovada": 1}
    assert {k: v for k, v in corpo["dias"][2].items() if k != "dia"} == vazio
    assert corpo["dias"][3]["tipos"] == {"video.criado": 1}


def _run(services, criada_em, status, canal="UC1", somente_leitura=0):
    with services.commands.db.transaction(immediate=True) as conn:
        _, run = ControlPlaneService.enfileirar(
            conn, tema="t", tese=None, priority=50, config_snapshot={},
            workflow_version=1, git_commit="x", canal_id=canal)
        conn.execute("UPDATE runs SET status=?, created_at=?, is_read_only=? WHERE id=?",
                     (status, criada_em, somente_leitura, run.id))


def test_resumo_conta_videos_por_criacao_e_estado_final(client, services):
    _run(services, "2026-12-05T02:30:00+00:00", "completed")   # 04/12 local
    _run(services, "2026-12-04T15:00:00+00:00", "failed")      # 04/12 local
    _run(services, "2026-12-04T16:00:00+00:00", "completed")
    _run(services, "2026-12-04T17:00:00+00:00", "running")     # não terminou: fora
    _run(services, "2026-12-04T17:00:00+00:00", "completed", somente_leitura=1)  # importada: fora
    _run(services, "2026-12-04T17:00:00+00:00", "completed", canal="UC2")
    r = client.get("/api/canais/UC1/atividades/resumo?de=2026-12-04&ate=2026-12-05")
    dias = {d["dia"]: d for d in r.json()["dias"]}
    assert dias["2026-12-04"]["videos"] == {"concluidos": 2, "falhas": 1}
    assert dias["2026-12-05"]["videos"] == {"concluidos": 0, "falhas": 0}


def test_resumo_periodo_longo_ou_invertido_da_422(client):
    r = client.get("/api/canais/UC1/atividades/resumo?de=2026-12-05&ate=2026-12-04")
    assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "periodo_invalido"
    r = client.get("/api/canais/UC1/atividades/resumo?de=2026-01-01&ate=2026-12-04")
    assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "periodo_invalido"
    # 92 dias exatos passa; 93 não
    assert client.get("/api/canais/UC1/atividades/resumo?de=2026-09-03&ate=2026-12-03").status_code == 200
    assert client.get("/api/canais/UC1/atividades/resumo?de=2026-09-02&ate=2026-12-03").status_code == 422
    assert client.get("/api/canais/UC1/atividades/resumo").status_code == 422


def test_faixa_do_dia_local_respeita_horario_de_verao():
    from zoneinfo import ZoneInfo

    from forge.services.atividades import faixa_de_dias_locais as _faixa

    ny = ZoneInfo("America/New_York")
    inicio, fim = _faixa(date(2026, 3, 8), date(2026, 3, 8), ny)  # dia de 23 horas
    assert (fim.astimezone(UTC) - inicio.astimezone(UTC)).total_seconds() == 23 * 3600
    assert inicio.astimezone(UTC).hour == 5 and fim.astimezone(UTC).hour == 4
