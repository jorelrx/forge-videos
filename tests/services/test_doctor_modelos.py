from __future__ import annotations

from forge.domain.configuracao_modelos import LinhaModelo
from forge.infrastructure.config import Settings
from forge.repositories.configuracao_modelos import ConfiguracaoModelosRepository
from forge.repositories.connection import Database
from forge.repositories.schema import init_db
from forge.services.preflight import PreflightReport
from forge.studio import doctor


def test_doctor_julga_o_provider_efetivo(tmp_path, monkeypatch, capsys):
    s = Settings(_env_file=None, provider="codex", studio_db_path=tmp_path / "forge.db")
    db = Database(s.studio_db_path)
    init_db(db)
    ConfiguracaoModelosRepository(db).gravar(
        LinhaModelo("producao", "claude", None, None, None, "pessoa", "2026-12-07T00:00:00+00:00")
    )
    vistos = []

    def falso(settings, **_):
        vistos.append(settings.provider)
        return PreflightReport(checks=[])

    monkeypatch.setattr(doctor, "get_settings", lambda: s)
    monkeypatch.setattr(doctor, "check_preflight", falso)
    assert doctor.main(["--migrate"]) == 0
    assert vistos == ["claude"]
    capsys.readouterr()
