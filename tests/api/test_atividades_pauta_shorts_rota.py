"""Quem agiu chega aos marcos de pauta e de Shorts pelas rotas."""
from __future__ import annotations

from pathlib import Path

from forge.services.shorts import aprovar_propostas

from .test_board_aprovacao import aprovar, pauta_pronta
from .test_shorts import _gerar, longo  # noqa: F401


def _linhas(services, tipo):
    with services.commands.db.connection() as conn:
        return conn.execute("SELECT * FROM atividades WHERE tipo=? ORDER BY id", (tipo,)).fetchall()


def test_aprovar_pauta_pelo_board_grava_a_conta_nos_dois_marcos(client, services):
    resposta = aprovar(client, pauta_pronta(client))
    [video] = _linhas(services, "video.criado")
    [pauta] = _linhas(services, "pauta.aprovada")
    assert video["conta_id"] == "pessoa" and pauta["conta_id"] == "pessoa"
    assert video["run_id"] == pauta["run_id"] == resposta["run_id"]


def test_aprovar_proposta_pela_rota_leva_a_conta_ao_marco_e_ao_video_criado(client, services, longo):  # noqa: F811
    lote = _gerar(client, longo)
    pid = lote["propostas"][0]["id"]
    resposta = client.post(f"/api/runs/{longo}/shorts/propostas/aprovar", json={"proposta_ids": [pid]})
    assert resposta.status_code == 200, resposta.text
    short_id = resposta.json()["aprovadas"][pid]
    [proposta] = _linhas(services, "shorts.proposta_aprovada")
    assert (proposta["ator"], proposta["conta_id"]) == ("criador", "pessoa")
    [criado] = [m for m in _linhas(services, "video.criado") if m["run_id"] == short_id]
    assert criado["conta_id"] == "pessoa"
    assert len(_linhas(services, "shorts.lote_gerado")) == 1


def test_descartar_proposta_pela_rota_leva_a_conta(client, services, longo):  # noqa: F811
    pid = _gerar(client, longo)["propostas"][0]["id"]
    assert client.post(f"/api/runs/{longo}/shorts/propostas/descartar",
                       json={"proposta_ids": [pid]}).status_code == 200
    [marco] = _linhas(services, "shorts.proposta_descartada")
    assert (marco["ator"], marco["conta_id"]) == ("criador", "pessoa")


def test_marca_da_mente_no_snapshot_extra_vira_ator_mente(client, services, settings, longo):  # noqa: F811
    pid = _gerar(client, longo)["propostas"][0]["id"]
    aprovar_propostas(
        services.commands.db, longo, [pid], runs_dir=Path(settings.studio_runs_dir),
        workflow_version=services.workflow_version, git_commit=services.git_commit,
        extra_snapshot={"mente_canal": {"sessao_id": "s1"}},
    )
    [marco] = _linhas(services, "shorts.proposta_aprovada")
    assert marco["ator"] == "mente" and marco["conta_id"] is None
