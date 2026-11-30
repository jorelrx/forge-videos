from __future__ import annotations

from datetime import UTC, datetime, timedelta

from forge.infrastructure.config import Settings
from forge.repositories.connection import Database
from forge.repositories.demanda import DemandaRepository
from forge.repositories.schema import init_db
from forge.services.demanda import DemandaService, demanda_service_padrao
from forge.services.mente_canal_coleta_aberta import ResultadoAberto

T0 = datetime(2026, 11, 28, 12, tzinfo=UTC)


class ColetorFalso:
    def __init__(self, sug=None, bus=None):
        self.sug = sug or ResultadoAberto("ok", ["estoicismo na prática", "como estoicismo"],
                                          operacao="aberta.sugestoes")
        self.bus = bus or ResultadoAberto(
            "ok", [{"video_id": f"v{i}", "titulo": f"Estoicismo e calma {i}", "canal_id": f"c{i}",
                    "views": 1000 * (i + 1), "duracao": 600, "publicado_em": None}
                   for i in range(4)], operacao="aberta.busca")
        self.idas = 0

    def sugestoes(self, termo):
        self.idas += 1
        return self.sug

    def buscar_videos(self, consulta, maximo):
        self.idas += 1
        return self.bus


def _montar(tmp_path, coletor=None, **kw):
    db = Database(tmp_path / "d.db")
    init_db(db)
    relogio = {"agora": T0}
    coletor = coletor or ColetorFalso()
    s = DemandaService(DemandaRepository(db), coletor, Settings(), agora=lambda: relogio["agora"], **kw)
    return s, coletor, relogio, s.repo


def test_demanda_normaliza_termo_no_cache(tmp_path):
    s, coletor, _, _ = _montar(tmp_path)
    primeira = s.pesquisar("Estoicismo ")
    r = s.pesquisar("estoicismo")
    assert primeira["do_cache"] is False and r["termo"] == "estoicismo"
    assert r["do_cache"] is True and coletor.idas == 2
    assert set(r) == set(primeira)
    assert r["demanda"] == primeira["demanda"] and r["concorrencia"] == primeira["concorrencia"]
    assert r["rotulo"] == "sinais relativos, sem volume de busca"


def test_cache_vence_apos_validade(tmp_path):
    s, coletor, relogio, _ = _montar(tmp_path)
    s.pesquisar("estoicismo")
    relogio["agora"] = T0 + timedelta(days=6)
    assert s.pesquisar("estoicismo")["do_cache"] is True
    relogio["agora"] = T0 + timedelta(days=7)
    assert s.pesquisar("estoicismo")["do_cache"] is False
    assert coletor.idas == 4


def test_falha_total_nao_grava(tmp_path):
    coletor = ColetorFalso(ResultadoAberto("erro", operacao="aberta.sugestoes"),
                           ResultadoAberto("bloqueado", operacao="aberta.busca"))
    s, _, _, repo = _montar(tmp_path, coletor)
    r = s.pesquisar("estoicismo")
    assert r["estado"] == "bloqueado" and r["do_cache"] is False
    assert repo.ler("estoicismo", "pt", "BR") is None


def test_pior_estado_ordem(tmp_path):
    coletor = ColetorFalso(ResultadoAberto("sem_dado"), ResultadoAberto("indisponivel"))
    s, _, _, _ = _montar(tmp_path, coletor)
    assert s.pesquisar("x")["estado"] == "indisponivel"


def test_parcial_responde_ok_mas_nao_grava(tmp_path):
    # Uma metade que falhou ficaria 7 dias no cache: a próxima chamada tenta de novo.
    coletor = ColetorFalso(bus=ResultadoAberto("erro", operacao="aberta.busca"))
    s, _, _, repo = _montar(tmp_path, coletor)
    r = s.pesquisar("estoicismo")
    assert r["estado"] == "ok" and r["concorrencia"]["total"] == 0
    assert r["sugestoes"] and r["do_cache"] is False
    assert repo.ler("estoicismo", "pt", "BR") is None
    assert s.pesquisar("estoicismo")["do_cache"] is False


def test_sem_dado_e_resposta_definitiva_e_grava(tmp_path):
    coletor = ColetorFalso(bus=ResultadoAberto("sem_dado", operacao="aberta.busca"))
    s, _, _, repo = _montar(tmp_path, coletor)
    assert s.pesquisar("estoicismo")["estado"] == "ok"
    assert repo.ler("estoicismo", "pt", "BR") is not None


def test_busca_incompleta_nao_grava(tmp_path):
    # O YouTube às vezes devolve a busca plana sem views nem canal; a concorrência
    # sairia vazia e ficaria no cache por 7 dias.
    sem_views = [{"video_id": f"v{i}", "titulo": f"T{i}", "canal_id": None, "views": None,
                  "duracao": 600, "publicado_em": None} for i in range(4)]
    coletor = ColetorFalso(bus=ResultadoAberto("ok", sem_views, motivo="busca_incompleta",
                                               operacao="aberta.busca"))
    s, _, _, repo = _montar(tmp_path, coletor)
    r = s.pesquisar("estoicismo")
    assert r["estado"] == "ok" and r["concorrencia"]["mediana_views"] is None
    assert repo.ler("estoicismo", "pt", "BR") is None


def test_ao_chamar_recebe_operacoes(tmp_path):
    ops: list[str] = []
    s, _, _, _ = _montar(tmp_path, ao_chamar=ops.append)
    s.pesquisar("estoicismo")
    s.pesquisar("estoicismo")
    assert ops == ["aberta.sugestoes", "aberta.busca"]


def test_padrao_none_com_coleta_desligada(tmp_path):
    db = Database(tmp_path / "d.db")
    init_db(db)
    assert demanda_service_padrao(db, Settings(mente_canal_coleta_aberta=False)) is None
    assert isinstance(demanda_service_padrao(db, Settings(mente_canal_coleta_aberta=True)), DemandaService)
