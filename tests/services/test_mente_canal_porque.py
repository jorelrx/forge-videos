from __future__ import annotations

import sqlite3

import pytest

from forge.infrastructure.config import Settings
from forge.repositories.connection import Database
from forge.repositories.schema import init_db
from forge.services.control_plane import ControlPlaneService
from forge.services.mente_canal_porque import resolver_referencias, titulos_das_execucoes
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
