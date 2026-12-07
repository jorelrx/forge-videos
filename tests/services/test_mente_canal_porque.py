from __future__ import annotations

import sqlite3

import pytest

from forge.infrastructure.config import Settings
from forge.repositories.connection import Database
from forge.repositories.schema import init_db
from forge.services.control_plane import ControlPlaneService
from forge.repositories.mente_canal import MenteRepository
from forge.services.mente_canal_porque import (
    ROTULO_SINAL,
    porque_da_execucao,
    resolver_referencias,
    titulos_das_execucoes,
)
from forge.services.persistencia import gravar_modelo
from forge.services.publicacao import EstadoPublicacao

C = "UC1"
VIDEO = "abcdefghijk"


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path / "p.db")
    init_db(db)
    return db


@pytest.fixture
def runs_dir(tmp_path):
    return Settings(_env_file=None, studio_runs_dir=tmp_path / "runs").studio_runs_dir


def _run(db, *, canal=C, tema="t", snapshot=None):
    with db.transaction(immediate=True) as conn:
        _, run = ControlPlaneService.enfileirar(
            conn, tema=tema, tese=None, priority=50, config_snapshot=snapshot or {},
            workflow_version=1, git_commit="x", canal_id=canal)
    return run.id


def _publicar(runs_dir, run_id, video_id=VIDEO, canal=C):
    gravar_modelo(runs_dir / run_id / "video" / "publicacao.json", EstadoPublicacao(
        etapa="concluida", titulo="x", video_id=video_id, canal_id=canal))


def _catalogo(db, video_id=VIDEO, titulo="Título público", canal=C):
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO catalogo_canal (canal_id, video_id, titulo, publicado_em) VALUES (?, ?, ?, '2026-01-01T00:00:00Z')",
                     (canal, video_id, titulo))


def test_titulo_prefere_catalogo_depois_pauta_depois_tema(db, runs_dir):
    _catalogo(db)
    a = _run(db, tema="tema a")
    _publicar(runs_dir, a)
    b = _run(db, snapshot={"pauta_aprovada": {"titulo": "Título da pauta"}})
    c = _run(db, tema="tema c")
    assert titulos_das_execucoes(db, runs_dir, C, [a, b, c]) == {
        a: "Título público", b: "Título da pauta", c: "tema c"}


def test_titulo_ignora_run_de_outro_canal(db, runs_dir):
    outra = _run(db, canal="UC2")
    assert titulos_das_execucoes(db, runs_dir, C, [outra, "naoexiste"]) == {}


def test_titulo_com_publicacao_ilegivel_cai_para_pauta(db, runs_dir):
    a = _run(db, snapshot={"pauta_aprovada": {"titulo": "Pauta"}})
    caminho = runs_dir / a / "video" / "publicacao.json"
    caminho.parent.mkdir(parents=True)
    caminho.write_text("{ruim", encoding="utf-8")
    assert titulos_das_execucoes(db, runs_dir, C, [a]) == {a: "Pauta"}


def test_titulo_com_pauta_vazia_usa_tema(db, runs_dir):
    a = _run(db, tema="tema", snapshot={"pauta_aprovada": {"titulo": "  "}})
    assert titulos_das_execucoes(db, runs_dir, C, [a]) == {a: "tema"}


def test_referencia_por_prefixo_unico_e_video(db, runs_dir):
    _catalogo(db)
    a = _run(db)
    _publicar(runs_dir, a)
    refs = resolver_referencias(db, runs_dir, C, [a[:8], VIDEO, a[:8]])
    assert refs == [
        {"id": a[:8], "tipo": "run", "id_completo": a, "titulo": "Título público"},
        {"id": VIDEO, "tipo": "video", "id_completo": VIDEO, "titulo": "Título público"}]
    assert resolver_referencias(db, runs_dir, C, [a])[0]["id_completo"] == a


def test_prefixo_ambiguo_e_hex_comum_ficam_de_fora(db, runs_dir):
    r1, r2 = _run(db), _run(db)
    # Força o prefixo igual; a conexão crua não liga as chaves estrangeiras.
    conn = sqlite3.connect(db.path)
    conn.execute("UPDATE runs SET id = 'aaaaaaaa-0000' WHERE id = ?", (r1,))
    conn.execute("UPDATE runs SET id = 'aaaaaaaa-1111' WHERE id = ?", (r2,))
    conn.commit()
    conn.close()
    assert resolver_referencias(db, runs_dir, C, ["aaaaaaaa", "deadbeef"]) == []


def test_referencia_de_outro_canal_fica_de_fora(db, runs_dir):
    _catalogo(db, canal="UC2")
    outra = _run(db, canal="UC2")
    assert resolver_referencias(db, runs_dir, C, [outra[:8], outra, VIDEO]) == []


# --- porquê de uma execução -------------------------------------------------

PAUTA = {"tema": "Desmarcar compromisso", "titulo": "Como desmarcar", "promessa": "Mostrar como avisar cedo.",
         "aprovacao_id": "a1", "revisao": 0}


def _sessao(db, tipo="ciclo_diario"):
    return MenteRepository(db).abrir_sessao(C, tipo, None, "m")


def _snap(sessao, **extra):
    return {"mente_canal": {"sessao_id": sessao}, "pauta_aprovada": dict(PAUTA), **extra}


def _passo(db, sid, ferramenta, entrada, saida, estado="ok"):
    MenteRepository(db).adicionar_passo(sid, ferramenta, entrada, saida, estado, 1)


def _verificacao(consultas):
    return {"tema": "Desmarcar compromisso", "consultas": consultas, "recebidas": 12, "aprovadas": 9,
            "juiz": "aplicado", "sustentado": True, "livros": ["Livro A"],
            "passagens": [{"path": f"l/{i}", "livro": "Livro A", "trecho": "x"} for i in range(20)],
            "demanda": {"termo": "como voltar atrás", "estado": "ok", "do_cache": False,
                        "coletado_em": "2026-12-05T09:02:35+00:00",
                        "demanda": {"total_sugestoes": 0, "interrogativas": [], "rotulo": "r"},
                        "concorrencia": {"total": 20, "mediana_views": 805541.5}}}


def test_porque_monta_a_cadeia_completa(db, runs_dir):
    sid = _sessao(db)
    run = _run(db, tema="Desmarcar compromisso", snapshot=_snap(sid))
    _passo(db, sid, "resumo_canal", {}, {})
    _passo(db, sid, "pesquisar_demanda", {"termo": "desmarcar compromisso"},
           {"termo": "dizer não sem culpa", "estado": "ok",
            "demanda": {"total_sugestoes": 2, "interrogativas": ["como dizer nao sem culpa"] * 7},
            "concorrencia": {"total": 20, "mediana_views": 30700.0}})
    _passo(db, sid, "pesquisar_demanda", {"termo": "fora"}, {"termo": "fora", "estado": "bloqueado"})
    _passo(db, sid, "verificar_tema", {"tema": "desmarcar COMPROMISSO", "consultas": ["c1"]},
           _verificacao(["c1"]))
    _passo(db, sid, "gerar_video", {"justificativa": "Porque sim.", "licoes": []}, {"run_id": run})
    (runs_dir / run).mkdir(parents=True)
    (runs_dir / run / "02-plan-r1.md").write_text("---\nx: 1\n---\n## Tese\n\nA tese.\n", encoding="utf-8")
    p = porque_da_execucao(db, runs_dir, C, run)
    assert p["justificativa"] == "Porque sim."
    assert p["sinais"] == ["Resumo do canal", "Demanda", "Acervo"]
    assert p["acervo"]["aprovadas"] == 9 and len(p["acervo"]["passagens"]) <= 15
    assert p["acervo"]["livros"] == ["Livro A"]
    assert p["demanda"]["pesquisas"] == [{
        "termo": "dizer não sem culpa", "total_sugestoes": 2, "interrogativas": ["como dizer nao sem culpa"] * 5,
        "mediana_views": 30700.0, "videos_concorrentes": 20}]
    assert p["demanda"]["verificacao"] == {
        "termo": "como voltar atrás", "total_sugestoes": 0, "interrogativas": [],
        "mediana_views": 805541.5, "videos_concorrentes": 20}
    assert p["tese"] == {"texto": "A tese.", "eixo": None}
    assert p["pauta"]["promessa"] == "Mostrar como avisar cedo."
    assert "aprovacao_id" not in p["pauta"]
    assert p["sessao"]["id"] == sid and p["fluxo"]["id"] == "padrao" and p["fluxo"]["nome"] == "Padrão"
    assert p["titulo"] == "Como desmarcar" and p["short"] is None and p["licoes"] == []


def test_porque_traz_variedade(db, runs_dir):
    sid = _sessao(db)
    run = _run(db, snapshot=_snap(sid, variedade={
        "eixo": "ciencia", "familia": "disputas", "autores": {"newton": 3},
        "autores_principais": ["Newton"], "origem": "estudo", "novidade": "julgada",
        "motivo": "Eixo novo.", "passagens": ["x/1"],
        "travas": {"eixos_travados": ["estoicismo"], "autores_travados": ["Epictetus"],
                   "familias_recentes": ["trabalho", "lazer"]}}))
    p = porque_da_execucao(db, runs_dir, C, run)
    assert p["variedade"] == {"origem": "estudo", "eixo": "ciencia", "familia": "disputas",
                              "autores_principais": ["Newton"], "novidade": "julgada", "motivo": "Eixo novo.",
                              "travas": {"eixos_travados": ["estoicismo"], "autores_travados": ["Epictetus"],
                                         "familias_recentes": ["trabalho", "lazer"]}}


def test_porque_sem_variedade_e_none(db, runs_dir):
    sid = _sessao(db)
    antigo = _run(db, snapshot=_snap(sid))
    ruim = _run(db, snapshot=_snap(sid, variedade="lixo"))
    assert porque_da_execucao(db, runs_dir, C, antigo)["variedade"] is None
    assert porque_da_execucao(db, runs_dir, C, ruim)["variedade"] is None


def test_porque_variedade_tolera_valores_malformados(db, runs_dir):
    sid = _sessao(db)
    run = _run(db, snapshot=_snap(sid, variedade={"origem": 5, "autores_principais": "x", "familia": 3}))
    v = porque_da_execucao(db, runs_dir, C, run)["variedade"]
    assert v == {"origem": None, "eixo": None, "familia": None, "autores_principais": [],
                 "novidade": None, "motivo": None, "travas": None}


def test_porque_travas_malformadas(db, runs_dir):
    sid = _sessao(db)
    run = _run(db, snapshot=_snap(sid, variedade={
        "eixo": "ciencia", "travas": {"eixos_travados": "x", "autores_travados": [3, " Seneca "]}}))
    assert porque_da_execucao(db, runs_dir, C, run)["variedade"]["travas"] == {
        "eixos_travados": [], "autores_travados": ["Seneca"], "familias_recentes": []}
    lixo = _run(db, snapshot=_snap(sid, variedade={"eixo": "ciencia", "travas": "lixo"}))
    assert porque_da_execucao(db, runs_dir, C, lixo)["variedade"]["travas"] is None


def test_porque_ignora_gerar_video_recusado_e_passos_depois(db, runs_dir):
    sid = _sessao(db)
    run = _run(db, snapshot=_snap(sid))
    _passo(db, sid, "verificar_tema", {"tema": "Desmarcar compromisso", "consultas": ["primeira"]},
           _verificacao(["primeira"]))
    _passo(db, sid, "gerar_video", {"justificativa": "recusado"}, {"erro": "x"}, estado="recusado")
    _passo(db, sid, "gerar_video", {"justificativa": "ok"}, {"run_id": run})
    _passo(db, sid, "verificar_tema", {"tema": "Desmarcar compromisso", "consultas": ["depois"]},
           _verificacao(["depois"]))
    p = porque_da_execucao(db, runs_dir, C, run)
    assert p["acervo"]["consultas"] == ["primeira"] and p["justificativa"] == "ok"


def test_porque_sem_passo_e_sem_plano(db, runs_dir):
    sid = _sessao(db)
    run = _run(db, snapshot=_snap(sid))
    p = porque_da_execucao(db, runs_dir, C, run)
    assert p["justificativa"] is None and p["acervo"] is None and p["tese"] is None
    assert p["demanda"] is None and p["sinais"] == [] and p["pauta"] is not None


def test_porque_licoes_e_pedido(db, runs_dir):
    sid = _sessao(db, "pedido_video")
    MenteRepository(db).adicionar_mensagem(sid, "criador", "Pedido de vídeo: x")
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO mente_canal_licoes (canal_id, sessao_id, regra, confianca, amostra, "
                     "videos_json, criada_em) VALUES (?, ?, 'Regra X', 'baixa', 1, '[]', '2026-01-01')",
                     (C, sid))
        lid = conn.execute("SELECT id FROM mente_canal_licoes").fetchone()[0]
    run = _run(db, snapshot=_snap(sid))
    _passo(db, sid, "gerar_video", {"justificativa": "j", "licoes": [lid]}, {"run_id": run})
    p = porque_da_execucao(db, runs_dir, C, run)
    assert p["licoes"] == [{"id": lid, "texto": "Regra X"}]
    assert p["sessao"]["pedido"] == "x"


def test_porque_do_short_derivado(db, runs_dir):
    sid = _sessao(db)
    origem = _run(db, tema="longo")
    run = _run(db, snapshot={
        "mente_canal": {"sessao_id": sid}, "formato": "short", "origem_run_id": origem,
        "proposta_short": {"gancho": "G", "ideia": "I", "trecho_base": {"secao": "Gancho", "trecho": "T"},
                           "fontes": ["l/1"]}})
    _passo(db, sid, "resumo_canal", {}, {})
    _passo(db, sid, "aprovar_short", {"proposta_id": "p"}, {"run_id": run})
    _passo(db, sid, "listar_videos", {}, {})
    p = porque_da_execucao(db, runs_dir, C, run)
    assert p["short"] == {"gancho": "G", "ideia": "I", "trecho": "T", "origem_run_id": origem,
                          "origem_titulo": "longo"}
    assert p["pauta"] is None and p["acervo"] is None and p["justificativa"] is None
    assert p["sinais"] == ["Resumo do canal"]


def test_porque_run_do_criador_ou_outro_canal_e_none(db, runs_dir):
    sid = _sessao(db)
    sem_marca = _run(db, snapshot={})
    outro = _run(db, canal="UC2", snapshot=_snap(sid))
    assert porque_da_execucao(db, runs_dir, C, sem_marca) is None
    assert porque_da_execucao(db, runs_dir, C, outro) is None
    assert porque_da_execucao(db, runs_dir, C, "naoexiste") is None
    assert ROTULO_SINAL["verificar_tema"] == "Acervo"


# --- Task 3: vídeo recente, vídeos das sessões, prompt ------------------------------------------

from datetime import UTC, datetime, timedelta  # noqa: E402

from forge.services.mente_canal_porque import video_recente, videos_das_sessoes  # noqa: E402

AGORA = datetime.now(UTC)
MENTE = {"mente_canal": {"sessao_id": "s"}}


def _status(db, run_id, status):
    with db.transaction(immediate=True) as conn:
        conn.execute("UPDATE runs SET status = ? WHERE id = ?", (status, run_id))


def _criado(db, run_id, quando):
    with db.transaction(immediate=True) as conn:
        conn.execute("UPDATE runs SET created_at = ? WHERE id = ?", (quando.isoformat(), run_id))


def _pub_estado(runs_dir, run_id, publicar_em=None):
    gravar_modelo(runs_dir / run_id / "video" / "publicacao.json", EstadoPublicacao(
        etapa="concluida", titulo="x", video_id=VIDEO, canal_id=C, publicar_em=publicar_em))


@pytest.mark.parametrize("status,publicacao,esperado", [
    ("queued", None, "produzindo"),
    ("running", None, "produzindo"),
    ("completed", None, "pronto"),
    ("completed", "futuro", "agendado"),
    ("completed", "sem_data", "publicado"),
    ("completed", "passado", "publicado"),
    ("failed", None, "falhou"),
    ("cancelled", None, "cancelado"),
])
def test_video_recente_situacoes(db, runs_dir, status, publicacao, esperado):
    run = _run(db, snapshot=dict(MENTE))
    _status(db, run, status)
    if publicacao == "futuro":
        _pub_estado(runs_dir, run, (AGORA + timedelta(days=2)).isoformat())
    elif publicacao == "passado":
        _pub_estado(runs_dir, run, (AGORA - timedelta(days=2)).isoformat())
    elif publicacao == "sem_data":
        _pub_estado(runs_dir, run)
    r = video_recente(db, runs_dir, C, AGORA)
    assert r["situacao"] == esperado and r["run_id"] == run
    assert r["fluxo"]["id"] == "padrao"


def test_video_recente_ignora_short_criador_e_antigo(db, runs_dir):
    _run(db, snapshot={**MENTE, "formato": "short"})
    _run(db)
    velho = _run(db, snapshot=dict(MENTE))
    _criado(db, velho, AGORA - timedelta(days=8))
    assert video_recente(db, runs_dir, C, AGORA) is None


def test_video_recente_pega_o_mais_novo(db, runs_dir):
    a = _run(db, snapshot=dict(MENTE), tema="a")
    b = _run(db, snapshot=dict(MENTE), tema="b")
    _criado(db, a, AGORA - timedelta(days=2))
    _criado(db, b, AGORA - timedelta(days=1))
    r = video_recente(db, runs_dir, C, AGORA)
    assert r["run_id"] == b and r["titulo"] == "b"


def test_videos_das_sessoes_em_lote(db, runs_dir):
    sid = MenteRepository(db).abrir_sessao(C, "ciclo_diario", None, "m")
    vazio = "sem-passos"
    run = _run(db, tema="t")
    MenteRepository(db).adicionar_passo(sid, "gerar_video", {}, {"run_id": run}, "ok", 1)
    MenteRepository(db).adicionar_passo(sid, "gerar_video", {}, {"run_id": "x"}, "erro", 1)
    assert videos_das_sessoes(db, runs_dir, C, [sid, vazio]) == {
        sid: [{"run_id": run, "titulo": "t"}], vazio: []}


def test_prompt_sistema_pede_relatorio_para_o_criador():
    from forge.prompts.loader import load_prompt
    texto = load_prompt("mente_canal_sistema")
    assert "Não cite nomes de ferramentas" in texto and "conclusão em uma frase" in texto


def test_titulo_do_catalogo_vazio_cai_para_pauta(db, runs_dir):
    _catalogo(db, titulo="")
    a = _run(db, tema="tema a", snapshot={"pauta_aprovada": {"titulo": "Da pauta"}})
    _publicar(runs_dir, a)
    assert titulos_das_execucoes(db, runs_dir, C, [a])[a] == "Da pauta"


def test_pedido_sem_prefixo_e_tema_livre(db, runs_dir):
    from forge.services.mente_canal import PEDIDO_COM_TEMA, PEDIDO_TEMA_LIVRE
    from forge.services.mente_canal_porque import _tema_do_pedido
    assert _tema_do_pedido(PEDIDO_COM_TEMA + "o sol") == "o sol"
    assert _tema_do_pedido(PEDIDO_TEMA_LIVRE) == "tema livre"


def test_video_recente_agendamento_cancelado(db, runs_dir):
    run = _run(db, snapshot=dict(MENTE))
    _status(db, run, "completed")
    gravar_modelo(runs_dir / run / "video" / "publicacao.json", EstadoPublicacao(
        etapa="concluida", titulo="x", video_id=VIDEO, canal_id=C,
        agendamento_cancelado_em=AGORA.isoformat()))
    assert video_recente(db, runs_dir, C, AGORA)["situacao"] == "agendamento_cancelado"


def test_toda_ferramenta_da_mente_tem_rotulo_ou_e_acao():
    import ast
    from pathlib import Path

    import forge.services.mente_canal_ferramentas as mod
    from forge.services.mente_canal_porque import _NAO_SINAL
    arvore = ast.parse(Path(mod.__file__).read_text(encoding="utf8"))
    nomes = {x.args[0].value for x in ast.walk(arvore)
             if isinstance(x, ast.Call) and getattr(x.func, "id", None) == "Ferramenta"
             and x.args and isinstance(x.args[0], ast.Constant)}
    assert len(nomes) > 30
    for nome in nomes:
        assert (nome in ROTULO_SINAL) != (nome in _NAO_SINAL), nome


def _indicacao(db, **extra):
    from datetime import UTC, datetime
    from forge.repositories.mente_canal_indicacoes import IndicacoesRepository
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO mente_canal_licoes (canal_id, regra, amostra, confianca, videos_json, criada_em) "
                     "VALUES (?, 'Regra da lição', 3, 'media', '[]', '2026-12-01T00:00:00+00:00')", (C,))
        licao = conn.execute("SELECT MAX(id) FROM mente_canal_licoes").fetchone()[0]
    return IndicacoesRepository(db).criar(
        C, origem="estudo", tema="Tema indicado", titulo="T", promessa="P", evidencia={"licoes": [licao]},
        verificacao={"consultas": ["q1"], "livros": [{"book_id": 1, "titulo": "Livro Indicado"}],
                     "autores": {}, "autores_principais": ["Newton"],
                     "passagens": [{"path": "l/1", "book_id": 1, "book_title": "Livro Indicado", "text": "Texto"}],
                     "verificada_em": "2026-12-03T00:00:00+00:00"},
        novidade={"julgada": True, "motivo": "novo", "mesmo_assunto_de": None, "julgada_em": "2026-12-03T00:00:00+00:00"},
        eixo="ciencia", familia="disputas", sessao_id=None, agente="estudos",
        agora=datetime(2026, 12, 3, tzinfo=UTC), **extra), licao


def test_porque_mostra_a_indicacao_feita_em_outra_sessao(db, runs_dir):
    ind, licao = _indicacao(db)
    sid = _sessao(db, "produtor")
    run = _run(db, snapshot=_snap(sid, variedade={"origem": "estudo", "indicacao_id": ind}))
    _passo(db, sid, "gerar_video", {"justificativa": "J", "licoes": []}, {"run_id": run})
    p = porque_da_execucao(db, runs_dir, C, run)
    assert p["indicacao"]["origem"] == "estudo" and p["indicacao"]["agente"] == "estudos"
    assert p["indicacao"]["evidencia"]["licoes"][0]["texto"] == "Regra da lição"
    assert p["acervo"]["livros"] == ["Livro Indicado"] and p["acervo"]["sustentado"] is True
    assert p["acervo"]["passagens"] == [{"path": "l/1", "trecho": "Texto"}]
    assert p["licoes"] == [{"id": licao, "texto": "Regra da lição"}]


def test_porque_de_run_sem_indicacao_fica_como_antes(db, runs_dir):
    sid = _sessao(db)
    run = _run(db, snapshot=_snap(sid, variedade={"origem": "estudo"}))
    p = porque_da_execucao(db, runs_dir, C, run)
    assert p["indicacao"] is None and p["acervo"] is None and p["licoes"] == []


def test_porque_com_indicacao_inexistente_fica_sem_indicacao(db, runs_dir):
    sid = _sessao(db)
    run = _run(db, snapshot=_snap(sid, variedade={"indicacao_id": "nao-existe"}))
    assert porque_da_execucao(db, runs_dir, C, run)["indicacao"] is None


@pytest.mark.parametrize("licoes", [None, 5, "abc", {"x": 1}])
def test_porque_tolera_licoes_da_evidencia_que_nao_sao_lista(db, runs_dir, licoes):
    import json

    ind, _ = _indicacao(db)
    with db.transaction(immediate=True) as conn:
        conn.execute("UPDATE mente_canal_indicacoes SET evidencia_json=? WHERE id=?",
                     (json.dumps({"licoes": licoes}), ind))
    sid = _sessao(db, "produtor")
    run = _run(db, snapshot=_snap(sid, variedade={"origem": "estudo", "indicacao_id": ind}))
    _passo(db, sid, "gerar_video", {"justificativa": "J", "licoes": []}, {"run_id": run})
    p = porque_da_execucao(db, runs_dir, C, run)
    assert p["licoes"] == [] and p["indicacao"]["evidencia"]["licoes"] == []
