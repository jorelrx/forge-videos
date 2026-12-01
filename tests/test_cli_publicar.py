import json

import pytest

from forge.infrastructure.config import Settings


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    settings = Settings(
        _env_file=None,
        youtube_canais_dir=tmp_path / "yt" / "canais",
        youtube_client_secrets=tmp_path / "yt" / "client_secret.json",
        studio_db_path=tmp_path / "studio.db",
    )
    monkeypatch.setattr("forge.cli.get_settings", lambda: settings)
    return settings


def conectar(settings, canal_id="UC1", titulo="Canal Um", conta="pessoa", revogado=False):
    """Vínculo como o Studio grava: arquivo `cliente: studio` + linha em `acesso_canais`."""
    import time
    from forge.repositories.connection import Database
    from forge.repositories.schema import init_db
    from forge.services.youtube_auth import ESCOPOS_CANAL
    pasta = settings.youtube_canais_dir / "vinculos"
    pasta.mkdir(parents=True, exist_ok=True)
    token = pasta / f"{conta}-{canal_id}.json"
    token.write_text(json.dumps({"cliente": "studio", "revogado": revogado, "tokens": {
        "access_token": "segredo-acesso", "refresh_token": "segredo-refresh",
        "expires_at": time.time() + 3600}}), encoding="utf-8")
    db = Database(settings.studio_db_path)
    init_db(db)
    with db.transaction() as conn:
        conn.execute("INSERT OR IGNORE INTO contas(id,nome) VALUES(?,?)", (conta, conta))
        conn.execute("INSERT INTO acesso_canais(conta_id,canal_id,titulo,credencial,escopos) "
                     "VALUES(?,?,?,?,?)", (conta, canal_id, titulo, str(token), " ".join(ESCOPOS_CANAL)))
    return token


def test_auth_youtube_status_sem_vinculo_manda_ao_studio(ambiente, capsys):
    from forge.cli import main
    assert main(["auth", "youtube", "status"]) == 1
    assert "conecte pelo Studio" in capsys.readouterr().err


def test_auth_youtube_login_aponta_o_studio(ambiente, capsys):
    from forge.cli import main
    assert main(["auth", "youtube", "login"]) == 1
    assert "Studio" in capsys.readouterr().err
    assert not ambiente.youtube_canais_dir.exists()


def test_auth_youtube_status_lista_canais_sem_mostrar_token(ambiente, capsys):
    from forge.cli import main
    conectar(ambiente)
    conectar(ambiente, "UC2", "Canal Dois", revogado=True)
    assert main(["auth", "youtube", "status"]) == 0
    saida = capsys.readouterr().out
    assert "Canal Um (UC1)\n" in saida
    assert "Canal Dois (UC2) [reconectar no Studio]" in saida
    assert "segredo" not in saida


def test_publicar_repassa_titulo_por_indice_e_agenda(ambiente, tmp_path, monkeypatch, capsys):
    from forge.cli import main
    from forge.services.publicacao import EstadoPublicacao
    run = tmp_path / "run"
    (run / "video").mkdir(parents=True)
    (run / "video" / "embalagem.json").write_text(json.dumps({
        "titulos": [{"texto": "A"}, {"texto": "B"}],
        "thumbnail": {"texto": "x", "prompt": "y"}, "descricao": "d",
    }), encoding="utf-8")
    pedidos = {}

    def falso(run_dir, *, cliente, settings, titulo, publicar_em, ao_progredir=None,
              canal_id=None, **_):
        pedidos.update(run=run_dir, titulo=titulo, publicar_em=publicar_em, canal_id=canal_id)
        return EstadoPublicacao(etapa="concluida", titulo=titulo, video_id="vid")

    conectar(ambiente)
    monkeypatch.setattr("forge.services.publicacao.publicar", falso)
    assert main(["publicar", str(run), "--titulo", "2", "--agendar", "2026-11-21T18:00-03:00"]) == 0
    assert pedidos["titulo"] == "B"
    assert pedidos["canal_id"] == "UC1"
    assert pedidos["publicar_em"].isoformat() == "2026-11-21T18:00:00-03:00"
    assert "https://studio.youtube.com/video/vid/edit" in capsys.readouterr().out


def test_publicar_erro_vira_exit_1_com_mensagem(ambiente, tmp_path, monkeypatch, capsys):
    from forge.cli import main
    from forge.services.youtube import YouTubeQuotaError

    def falso(*args, **kwargs):
        raise YouTubeQuotaError("Cota esgotada")

    conectar(ambiente)
    monkeypatch.setattr("forge.services.publicacao.publicar", falso)
    assert main(["publicar", str(tmp_path)]) == 1
    assert "Cota esgotada" in capsys.readouterr().err


def test_publicar_titulo_indice_fora_da_lista(ambiente, tmp_path, capsys):
    from forge.cli import main
    (tmp_path / "video").mkdir()
    (tmp_path / "video" / "embalagem.json").write_text(json.dumps({
        "titulos": [{"texto": "A"}], "thumbnail": {"texto": "x", "prompt": "y"}, "descricao": "d",
    }), encoding="utf-8")
    assert main(["publicar", str(tmp_path), "--titulo", "3"]) == 1
    assert "título" in capsys.readouterr().err.lower()


def test_publicar_sem_canal_conectado_explica(ambiente, tmp_path, capsys):
    from forge.cli import main
    assert main(["publicar", str(tmp_path)]) == 1
    assert "conecte pelo Studio" in capsys.readouterr().err


def test_publicar_com_dois_canais_exige_canal(ambiente, tmp_path, capsys):
    from forge.cli import main
    conectar(ambiente)
    conectar(ambiente, "UC2", "Canal Dois")
    assert main(["publicar", str(tmp_path)]) == 1
    assert "--canal: UC1, UC2" in capsys.readouterr().err


def test_publicar_usa_o_vinculo_mais_recente_do_canal(ambiente, tmp_path, monkeypatch):
    import os
    from forge.cli import main
    from forge.services.publicacao import EstadoPublicacao
    antigo = conectar(ambiente, conta="a")
    novo = conectar(ambiente, conta="b")
    os.utime(antigo, (1, 1))
    usados = []
    monkeypatch.setattr("forge.services.youtube.YouTubeClient.__init__",
                        lambda self, token, **_: usados.append(token.__self__.path))
    monkeypatch.setattr("forge.services.publicacao.publicar",
                        lambda run_dir, **kw: EstadoPublicacao(etapa="concluida", titulo="A", video_id="v"))
    assert main(["publicar", str(tmp_path)]) == 0
    assert usados == [novo]


def test_publicar_canal_inexistente(ambiente, tmp_path, capsys):
    from forge.cli import main
    conectar(ambiente)
    assert main(["publicar", str(tmp_path), "--canal", "UC9"]) == 1
    assert "UC9" in capsys.readouterr().err


def test_publicar_passa_runs_root_das_settings(ambiente, tmp_path, monkeypatch):
    from forge.cli import main
    from forge.services.publicacao import EstadoPublicacao
    run = tmp_path / "run"
    (run / "video").mkdir(parents=True)
    (run / "video" / "embalagem.json").write_text(json.dumps({
        "titulos": [{"texto": "A"}], "thumbnail": {"texto": "x", "prompt": "y"}, "descricao": "d",
    }), encoding="utf-8")
    pedidos = {}

    def falso(run_dir, *, titulo, runs_root=None, **_):
        pedidos["runs_root"] = runs_root
        return EstadoPublicacao(etapa="concluida", titulo=titulo or "A", video_id="vid")

    conectar(ambiente)
    monkeypatch.setattr("forge.services.publicacao.publicar", falso)
    assert main(["publicar", str(run)]) == 0
    assert pedidos["runs_root"] == ambiente.studio_runs_dir
