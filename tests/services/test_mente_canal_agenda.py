"""Agenda de publicação da Mente: a varredura de um canal (`AgendaMente`)."""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from forge.repositories.mente_canal import MenteRepository
from forge.repositories.mente_canal_agenda import AgendaRepository
from forge.repositories.mente_canal_plano import PlanoRepository
from forge.repositories.shorts import ShortsRepository
from forge.services.agenda_shorts import irmaos_publicados, sugerir_data
from forge.services.mente_canal_agenda import AgendaMente, AgendaPublicacaoMente
from forge.services.origem_short import OrigemShort, gravar_origem, resolver_longo
from forge.services.publicacao import (
    EstadoPublicacao, OrdemDoShortRecusada, _gravar, marcar_agendamento_cancelado,
)
from forge.services.youtube import YouTubeAuthError

from .test_mente_canal_plano import (  # noqa: F401 - fixtures e auxiliares da Mente
    AGORA, C, CONTA, OUTRO, Falsos, _estado_fluxo, _run_pronta, db, settings,
)

SP = ZoneInfo("America/Sao_Paulo")
# AGORA é 09:00 em São Paulo: com 12 h de antecedência, o primeiro horário das 18 h é amanhã.
AMANHA_18 = datetime(2026, 11, 28, 18, tzinfo=SP)


def _z(quando: datetime) -> str:
    return quando.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class FalsosAgenda(Falsos):
    """`publicar` grava o `publicacao.json` como o Publicador faria ao começar o envio."""

    tentativas_publicar: list = field(default_factory=list)

    def _publicar(self, run_dir, titulo, quando) -> None:
        self.tentativas_publicar.append(Path(run_dir).name)
        super()._publicar(run_dir, titulo, quando)
        _gravar(Path(run_dir), EstadoPublicacao(etapa="enviando", titulo=titulo, publicar_em=_z(quando),
                                                canal_id=C))


class PublicadorFalso:
    def __init__(self) -> None:
        self.ativos: set[str] = set()

    def em_andamento(self, run_dir) -> bool:
        return Path(run_dir).name in self.ativos


class Relogio:
    def __init__(self, agora: datetime = AGORA) -> None:
        self.agora = agora

    def __call__(self) -> datetime:
        return self.agora


def _agenda(db, settings, falsos, publicador=None, relogio=None):
    return AgendaMente(db, settings, C, dono=CONTA, executores=falsos.executores(),
                       publicador=publicador or PublicadorFalso(), agora=relogio or Relogio())


def _criada(db, run_id, minutos):
    """Fixa `created_at`: a ordem dos longos é a da criação."""
    with db.transaction(immediate=True) as conn:
        conn.execute("UPDATE runs SET created_at=? WHERE id=?",
                     ((AGORA - timedelta(days=1) + timedelta(minutes=minutos)).isoformat(), run_id))


def _liberadas(db, settings, n, **kw):
    ids = []
    for i in range(n):
        run_id = _run_pronta(db, settings, **kw)
        _criada(db, run_id, i)
        ids.append(run_id)
    return ids


def _dir(settings, run_id) -> Path:
    return Path(settings.studio_runs_dir) / run_id


def _quando(texto: str | None) -> datetime | None:
    return datetime.fromisoformat(texto) if texto else None


def test_so_entram_runs_da_mente_concluidas_e_liberadas(db, settings):
    falsos = FalsosAgenda()
    plano_repo = PlanoRepository(db)
    _estado_fluxo(db, "aprovado")
    aprovada = _run_pronta(db, settings)
    do_criador = _run_pronta(db, settings, marca=False)
    falhou = _run_pronta(db, settings, status="failed")
    concluida = _run_pronta(db, settings)
    _gravar(_dir(settings, concluida), EstadoPublicacao(etapa="concluida", titulo="t", video_id="v1"))
    com_upload = _run_pronta(db, settings)
    _gravar(_dir(settings, com_upload), EstadoPublicacao(etapa="falhou", titulo="t", upload_uri="https://up/1"))
    sem_upload = _run_pronta(db, settings)
    _gravar(_dir(settings, sem_upload), EstadoPublicacao(etapa="falhou", titulo="t", erro_codigo="youtube_quota"))
    sem_embalagem = _run_pronta(db, settings)
    (_dir(settings, sem_embalagem) / "video" / "embalagem.json").unlink()
    recusada = _run_pronta(db, settings)
    d, _ = plano_repo.criar_decisao(C, "video", titulo="t", detalhe={}, quando=AGORA, run_id=recusada)
    plano_repo.resolver(C, d["id"], "recusar", conta="X", motivo="não", quando=AGORA)
    # Fluxo experimental: só com decisão aprovada.
    outra_versao = {"fluxo_geracao": {"id": "padrao", "nome": "x", "descricao": "d", "instrucoes": "outra versão"}}
    experimental = _run_pronta(db, settings, snapshot=outra_versao)
    decidida = _run_pronta(db, settings, snapshot=outra_versao)
    d, _ = plano_repo.criar_decisao(C, "video", titulo="t", detalhe={}, quando=AGORA, run_id=decidida)
    plano_repo.resolver(C, d["id"], "aprovar", conta="X", motivo=None, quando=AGORA)

    candidatos = _agenda(db, settings, falsos).candidatos()

    assert {c.run_id for c in candidatos} == {aprovada, sem_upload, decidida}
    assert not {do_criador, falhou, concluida, com_upload, sem_embalagem, recusada, experimental} & {
        c.run_id for c in candidatos}
    c = next(c for c in candidatos if c.run_id == aprovada)
    assert c.titulo == "Título 1" and c.formato == "longo" and c.derivado is False and c.sugestao is None


def test_plano_e_a_previa_e_o_passo_segue_o_plano(db, settings):
    falsos, publicador = FalsosAgenda(), PublicadorFalso()
    _estado_fluxo(db, "aprovado")
    r1, r2, r3 = _liberadas(db, settings, 3)
    agenda = _agenda(db, settings, falsos, publicador)

    plano = agenda.plano()
    assert [i["run_id"] for i in plano] == [r1, r2, r3]
    assert [_quando(i["publicar_em"]) for i in plano] == [AMANHA_18 + timedelta(days=d) for d in range(3)]
    assert all(i["motivo"] is None and i["espera_ate"] is None and i["pendencia"] is None for i in plano)
    assert plano[0]["titulo"] == "Título 1" and plano[0]["formato"] == "longo"

    r = agenda.passo()
    assert r == {"run_id": r1, "publicar_em": AMANHA_18.isoformat(), "codigo": None}
    assert falsos.publicacoes == [(_dir(settings, r1), "Título 1", AMANHA_18)]
    linha = AgendaRepository(db).tentativas(C)[r1]
    assert linha["codigo"] is None and linha["titulo"] == "Título 1" and linha["publicar_em"] == AMANHA_18
    with db.connection() as conn:
        assert conn.execute("SELECT sessao_id FROM mente_canal_publicacoes WHERE run_id=?",
                            (r1,)).fetchone()[0] is None

    publicador.ativos.add(r1)
    assert agenda.passo() is None
    assert len(falsos.publicacoes) == 1

    publicador.ativos.clear()
    r = agenda.passo()
    assert r == {"run_id": r2, "publicar_em": (AMANHA_18 + timedelta(days=1)).isoformat(), "codigo": None}
    assert [_quando(i["publicar_em"]) for i in agenda.plano()] == [AMANHA_18 + timedelta(days=2)]


def test_dia_do_longo_do_criador_e_ocupado(db, settings):
    falsos = FalsosAgenda()
    _estado_fluxo(db, "aprovado")
    do_criador = _run_pronta(db, settings, marca=False)
    _gravar(_dir(settings, do_criador), EstadoPublicacao(
        etapa="concluida", titulo="t", video_id="v1", publicar_em=_z(datetime(2026, 11, 28, 10, tzinfo=SP))))
    (r1,) = _liberadas(db, settings, 1)
    agenda = _agenda(db, settings, falsos)
    assert _quando(agenda.plano()[0]["publicar_em"]) == AMANHA_18 + timedelta(days=1)
    assert agenda.passo()["run_id"] == r1
    assert falsos.publicacoes[0][2] == AMANHA_18 + timedelta(days=1)


def test_longo_publicado_mais_cedo_hoje_ocupa_o_dia(db, settings):
    _estado_fluxo(db, "aprovado")
    do_criador = _run_pronta(db, settings, marca=False)  # sem linha em mente_canal_publicacoes
    _gravar(_dir(settings, do_criador), EstadoPublicacao(
        etapa="concluida", titulo="t", video_id="v1", publicar_em=_z(datetime(2026, 11, 27, 4, tzinfo=SP))))
    _liberadas(db, settings, 1)
    # 05:00 local: com 12 h de antecedência, hoje às 18 h ainda caberia.
    agenda = _agenda(db, settings, FalsosAgenda(), relogio=Relogio(datetime(2026, 11, 27, 5, tzinfo=SP)))
    assert _quando(agenda.plano()[0]["publicar_em"]) == AMANHA_18


def test_reconectar_tenta_cada_run_uma_vez_e_espera(db, settings):
    falsos, relogio = FalsosAgenda(erro_publicar=YouTubeAuthError("sem acesso")), Relogio()
    _estado_fluxo(db, "aprovado")
    r1, r2, r3 = _liberadas(db, settings, 3)
    agenda = _agenda(db, settings, falsos, relogio=relogio)

    for minuto, esperado in enumerate((r1, r2, r3)):
        relogio.agora = AGORA + timedelta(minutes=minuto)
        assert agenda.passo()["codigo"] == "reconectar"
        assert falsos.tentativas_publicar[-1] == esperado
    relogio.agora = AGORA + timedelta(minutes=3)
    assert agenda.passo() is None
    assert falsos.tentativas_publicar == [r1, r2, r3]
    assert [i["espera_ate"] is not None for i in agenda.plano()] == [True, True, True]
    assert [i["pendencia"] for i in agenda.plano()] == ["reconectar"] * 3

    pendencias = agenda.pendencias(ligada=True)
    assert [p["run_id"] for p in pendencias] == [r1, r2, r3]
    assert all(p["codigo"] == "reconectar" and p["titulo"] == "Título 1" for p in pendencias)
    assert _quando(pendencias[0]["proxima_em"]) == AGORA + timedelta(minutes=60)
    assert "sem acesso" in pendencias[0]["mensagem"]

    relogio.agora = AGORA + timedelta(minutes=61)
    falsos.erro_publicar = None
    assert agenda.passo() == {"run_id": r1, "publicar_em": AMANHA_18.isoformat(), "codigo": None}
    assert AgendaRepository(db).tentativas(C)[r1]["tentativas"] == 2


def test_falha_assincrona_sem_upload_volta_depois_da_espera(db, settings):
    settings = settings.model_copy(update={"mente_canal_max_publicacoes_semana": 1})
    falsos, relogio = FalsosAgenda(), Relogio()
    _estado_fluxo(db, "aprovado")
    (r1,) = _liberadas(db, settings, 1)
    agenda = _agenda(db, settings, falsos, relogio=relogio)
    assert agenda.passo()["codigo"] is None
    # O envio falha depois, na thread do Publicador, antes de qualquer byte.
    _gravar(_dir(settings, r1), EstadoPublicacao(
        etapa="falhou", titulo="Título 1", publicar_em=_z(AMANHA_18), erro="cota", erro_codigo="youtube_quota"))

    relogio.agora = AGORA + timedelta(minutes=5)
    assert agenda.reconciliar() == 1
    linha = AgendaRepository(db).tentativas(C)[r1]
    assert linha["codigo"] == "cota_youtube" and linha["mensagem"] == "cota"
    assert agenda.reconciliar() == 0
    assert agenda.passo() is None
    assert [p["codigo"] for p in agenda.pendencias(ligada=True)] == ["cota_youtube"]

    relogio.agora = AGORA + timedelta(minutes=61)
    assert _quando(agenda.plano()[0]["publicar_em"]) == AMANHA_18
    r = agenda.passo()
    assert r == {"run_id": r1, "publicar_em": AMANHA_18.isoformat(), "codigo": None}
    assert len(falsos.publicacoes) == 2


def test_linha_velha_da_propria_candidata_nao_ocupa_dia_nem_limite(db, settings):
    """A linha de `mente_canal_publicacoes` sem envio de pé (a API caiu antes do arquivo) é resto."""
    settings = settings.model_copy(update={"mente_canal_max_publicacoes_semana": 1})
    falsos = FalsosAgenda()
    _estado_fluxo(db, "aprovado")
    (r1,) = _liberadas(db, settings, 1)
    PlanoRepository(db).registrar_publicacao(
        C, r1, sessao_id=None, publicar_em=AMANHA_18, titulo="Título 1", quando=AGORA - timedelta(hours=3))
    agenda = _agenda(db, settings, falsos)
    assert _quando(agenda.plano()[0]["publicar_em"]) == AMANHA_18
    assert agenda.passo() == {"run_id": r1, "publicar_em": AMANHA_18.isoformat(), "codigo": None}


def test_falhou_com_upload_iniciado_ocupa_o_dia_e_o_limite(db, settings):
    settings = settings.model_copy(update={"mente_canal_max_publicacoes_semana": 2})
    falsos = FalsosAgenda()
    _estado_fluxo(db, "aprovado")
    parado, r1, r2 = _liberadas(db, settings, 3)
    _gravar(_dir(settings, parado), EstadoPublicacao(
        etapa="falhou", titulo="Parado", upload_uri="https://up/1", publicar_em=_z(AMANHA_18),
        erro="Upload terminou sem id de vídeo na resposta do YouTube", erro_codigo="youtube_error"))
    PlanoRepository(db).registrar_publicacao(
        C, parado, sessao_id=None, publicar_em=AMANHA_18, titulo="Parado", quando=AGORA)
    plano = _agenda(db, settings, falsos).plano()
    assert [i["run_id"] for i in plano] == [r1, r2]
    assert _quando(plano[0]["publicar_em"]) == AMANHA_18 + timedelta(days=1)
    # Com o limite de 2 em 7 dias e o parado contando, o segundo só cabe uma semana depois do parado.
    assert _quando(plano[1]["publicar_em"]) == AMANHA_18 + timedelta(days=7)


def test_falhou_com_upload_do_criador_ocupa_o_dia(db, settings):
    falsos = FalsosAgenda()
    _estado_fluxo(db, "aprovado")
    do_criador = _run_pronta(db, settings, marca=False)
    _gravar(_dir(settings, do_criador), EstadoPublicacao(
        etapa="falhou", titulo="t", upload_uri="https://up/1", publicar_em=_z(AMANHA_18)))
    sem_upload = _run_pronta(db, settings, marca=False)
    _gravar(_dir(settings, sem_upload), EstadoPublicacao(
        etapa="falhou", titulo="t", publicar_em=_z(AMANHA_18 + timedelta(days=1))))
    _liberadas(db, settings, 1)
    assert _quando(_agenda(db, settings, falsos).plano()[0]["publicar_em"]) == AMANHA_18 + timedelta(days=1)


def test_snapshot_que_nao_e_objeto_nao_derruba_o_plano(db, settings):
    _estado_fluxo(db, "aprovado")
    (r1,) = _liberadas(db, settings, 1)
    estranho = _run_pronta(db, settings)
    with db.transaction(immediate=True) as conn:
        conn.execute("UPDATE runs SET config_snapshot_json=? WHERE id=?", (json.dumps(["mente_canal"]), estranho))
    agenda = _agenda(db, settings, FalsosAgenda())
    assert [i["run_id"] for i in agenda.plano()] == [r1]
    assert agenda.passo()["run_id"] == r1


def test_envio_interrompido_vira_retomar_envio(db, settings):
    falsos = FalsosAgenda()
    _estado_fluxo(db, "aprovado")
    (r1,) = _liberadas(db, settings, 1)
    AgendaRepository(db).registrar_tentativa(
        C, r1, titulo="Título 1", publicar_em=AMANHA_18, quando=AGORA - timedelta(hours=2))
    _gravar(_dir(settings, r1), EstadoPublicacao(
        etapa="enviando", titulo="Título 1", upload_uri="https://up/1", publicar_em=_z(AMANHA_18)))
    agenda = _agenda(db, settings, falsos)

    assert agenda.passo() is None
    assert falsos.tentativas_publicar == []
    assert AgendaRepository(db).tentativas(C)[r1]["codigo"] == "retomar_envio"
    pendencias = agenda.pendencias(ligada=False)
    assert [p["codigo"] for p in pendencias] == ["retomar_envio"]
    assert pendencias[0]["proxima_em"] is None


def test_envio_recente_ou_em_andamento_nao_vira_retomar(db, settings):
    falsos, publicador = FalsosAgenda(), PublicadorFalso()
    _estado_fluxo(db, "aprovado")
    recente, ativo = _liberadas(db, settings, 2)
    for run_id, horas in ((recente, 0), (ativo, 2)):
        AgendaRepository(db).registrar_tentativa(
            C, run_id, titulo="t", publicar_em=AMANHA_18, quando=AGORA - timedelta(hours=horas))
        _gravar(_dir(settings, run_id), EstadoPublicacao(etapa="enviando", titulo="t", upload_uri="u"))
    publicador.ativos.add(ativo)
    assert _agenda(db, settings, falsos, publicador).reconciliar() == 0
    assert {t["codigo"] for t in AgendaRepository(db).tentativas(C).values()} == {None}


def test_falhou_velho_de_envio_em_andamento_nao_e_reconciliado(db, settings):
    """Nova tentativa ainda sem o primeiro `salvar`: o `falhou` do arquivo é o da tentativa anterior."""
    falsos, publicador = FalsosAgenda(), PublicadorFalso()
    _estado_fluxo(db, "aprovado")
    r1, r2 = _liberadas(db, settings, 2)
    AgendaRepository(db).registrar_tentativa(C, r1, titulo="Título 1", publicar_em=AMANHA_18, quando=AGORA)
    _gravar(_dir(settings, r1), EstadoPublicacao(
        etapa="falhou", titulo="Título 1", erro="cota", erro_codigo="youtube_quota"))
    publicador.ativos.add(r1)
    agenda = _agenda(db, settings, falsos, publicador)
    assert agenda.reconciliar() == 0
    assert agenda.passo() is None
    assert falsos.tentativas_publicar == []
    publicador.ativos.clear()
    assert agenda.reconciliar() == 1
    assert AgendaRepository(db).tentativas(C)[r1]["codigo"] == "cota_youtube"


def test_cancelada_nunca_volta_e_libera_o_dia(db, settings):
    falsos = FalsosAgenda()
    _estado_fluxo(db, "aprovado")
    r1, r2 = _liberadas(db, settings, 2)
    agenda = _agenda(db, settings, falsos)
    assert agenda.passo()["run_id"] == r1
    _gravar(_dir(settings, r1), EstadoPublicacao(
        etapa="concluida", titulo="Título 1", video_id="v1", publicar_em=_z(AMANHA_18)))
    marcar_agendamento_cancelado(_dir(settings, r1), AGORA)

    assert [c.run_id for c in agenda.candidatos()] == [r2]
    assert [(i["run_id"], _quando(i["publicar_em"])) for i in agenda.plano()] == [(r2, AMANHA_18)]
    assert agenda.passo()["run_id"] == r2
    assert falsos.publicacoes[-1][2] == AMANHA_18


def test_revogada_entre_plano_e_envio_nao_sobe(db, settings, monkeypatch):
    falsos = FalsosAgenda()
    _estado_fluxo(db, "aprovado")
    (r1,) = _liberadas(db, settings, 1)
    agenda = _agenda(db, settings, falsos)
    assert [i["run_id"] for i in agenda.plano()] == [r1]

    plano_original = agenda.plano

    def plano_e_revoga():
        itens = plano_original()
        _estado_fluxo(db, "rebaixado")  # o criador rebaixa o fluxo entre o plano e o envio
        return itens

    monkeypatch.setattr(agenda, "plano", plano_e_revoga)
    r = agenda.passo()
    assert r["run_id"] == r1 and r["codigo"] == "requer_aprovacao"
    assert falsos.publicacoes == [] and falsos.tentativas_publicar == []
    assert AgendaRepository(db).tentativas(C)[r1]["codigo"] == "requer_aprovacao"
    monkeypatch.undo()
    assert agenda.candidatos() == []
    assert agenda.passo() is None


def test_rebaixada_antes_do_passo_nem_e_tentada(db, settings):
    falsos = FalsosAgenda()
    _estado_fluxo(db, "aprovado")
    _liberadas(db, settings, 1)
    agenda = _agenda(db, settings, falsos)
    assert len(agenda.plano()) == 1
    _estado_fluxo(db, "rebaixado")
    assert agenda.passo() is None
    assert falsos.tentativas_publicar == [] and AgendaRepository(db).tentativas(C) == {}


def test_short_espera_o_longo_e_usa_a_sugestao(db, settings):
    falsos = FalsosAgenda()
    _estado_fluxo(db, "aprovado")
    (longo,) = _liberadas(db, settings, 1)
    short = _run_pronta(db, settings, snapshot={"formato": "short"})
    _criada(db, short, 5)
    gravar_origem(_dir(settings, short), OrigemShort(origem_run_id=longo, origem_tema="t"))
    agenda = _agenda(db, settings, falsos)

    itens = {i["run_id"]: i for i in agenda.plano()}
    assert itens[short]["publicar_em"] is None and itens[short]["motivo"] == "video_do_longo"
    assert itens[short]["formato"] == "short"
    assert agenda.passo()["run_id"] == longo
    _gravar(_dir(settings, longo), EstadoPublicacao(
        etapa="concluida", titulo="Título 1", video_id="vlongo", publicar_em=_z(AMANHA_18)))

    sugestao = sugerir_data(
        resolver_longo(_dir(settings, short), Path(settings.studio_runs_dir)),
        irmaos_publicados(ShortsRepository(db), _dir(settings, short), longo), AGORA)
    esperado = datetime.fromisoformat(sugestao.replace("Z", "+00:00"))
    candidato = next(c for c in agenda.candidatos() if c.run_id == short)
    assert candidato.derivado is True and candidato.sugestao == esperado
    (item,) = agenda.plano()
    assert item["run_id"] == short and _quando(item["publicar_em"]) == esperado
    r = agenda.passo()
    assert r["run_id"] == short and _quando(r["publicar_em"]) == esperado and r["codigo"] is None


def test_shorts_irmaos_liberados_juntos_ficam_dois_dias_separados(db, settings):
    _estado_fluxo(db, "aprovado")
    longo = _run_pronta(db, settings, marca=False)
    _gravar(_dir(settings, longo), EstadoPublicacao(
        etapa="concluida", titulo="Longo", video_id="vlongo", publicar_em=_z(AMANHA_18)))
    shorts = []
    for minutos in (5, 6):
        short = _run_pronta(db, settings, snapshot={"formato": "short"})
        _criada(db, short, minutos)
        gravar_origem(_dir(settings, short), OrigemShort(origem_run_id=longo, origem_tema="t"))
        shorts.append(short)
    agenda = _agenda(db, settings, FalsosAgenda())
    assert {c.origem_run_id for c in agenda.candidatos()} == {longo}
    itens = {i["run_id"]: _quando(i["publicar_em"]) for i in agenda.plano()}
    assert itens[shorts[1]] - itens[shorts[0]] >= timedelta(days=2)


def test_pendencia_some_quando_a_run_sai_da_lista(db, settings):
    falsos = FalsosAgenda(erro_publicar=YouTubeAuthError("x"))
    _estado_fluxo(db, "aprovado")
    r1, parado = _liberadas(db, settings, 2)
    agenda = _agenda(db, settings, falsos)
    assert agenda.passo()["codigo"] == "reconectar"
    repo = AgendaRepository(db)
    repo.registrar_tentativa(C, parado, titulo="Parado", publicar_em=AMANHA_18, quando=AGORA,
                             codigo="retomar_envio", mensagem="parou")
    _gravar(_dir(settings, parado), EstadoPublicacao(etapa="enviando", titulo="Parado", upload_uri="u"))
    assert {p["run_id"] for p in agenda.pendencias(ligada=True)} == {r1, parado}
    assert [p["run_id"] for p in agenda.pendencias(ligada=False)] == [parado]

    _estado_fluxo(db, "rebaixado")
    assert [p["run_id"] for p in agenda.pendencias(ligada=True)] == [parado]
    _gravar(_dir(settings, parado), EstadoPublicacao(etapa="concluida", titulo="Parado", video_id="v"))
    assert agenda.pendencias(ligada=True) == []


def test_titulo_invalido_e_ordem_do_short_sao_pendencias(db, settings):
    falsos = FalsosAgenda(erro_publicar=OrdemDoShortRecusada("antes do longo"))
    _estado_fluxo(db, "aprovado")
    (ordem,) = _liberadas(db, settings, 1)
    sem_titulos = _run_pronta(db, settings, titulos=0)
    _criada(db, sem_titulos, 10)
    relogio = Relogio()
    agenda = _agenda(db, settings, falsos, relogio=relogio)
    assert agenda.passo()["codigo"] == "ordem_do_short"
    relogio.agora = AGORA + timedelta(minutes=1)
    assert agenda.passo() == {"run_id": sem_titulos, "publicar_em": (AMANHA_18 + timedelta(days=1)).isoformat(),
                              "codigo": "titulo_invalido"}
    pendencias = {p["run_id"]: p for p in agenda.pendencias(ligada=True)}
    assert pendencias[ordem]["codigo"] == "ordem_do_short"
    assert pendencias[sem_titulos]["codigo"] == "titulo_invalido"
    assert pendencias[sem_titulos]["titulo"] == "t"  # sem título na embalagem, o tema


def test_excecao_inesperada_nao_trava_as_outras(db, settings):
    falsos, relogio = FalsosAgenda(erro_publicar=RuntimeError("disco")), Relogio()
    _estado_fluxo(db, "aprovado")
    r1, r2 = _liberadas(db, settings, 2)
    agenda = _agenda(db, settings, falsos, relogio=relogio)
    assert agenda.passo() == {"run_id": r1, "publicar_em": AMANHA_18.isoformat(), "codigo": "erro_inesperado"}
    linha = AgendaRepository(db).tentativas(C)[r1]
    assert linha["codigo"] == "erro_inesperado" and "disco" in linha["mensagem"]
    assert agenda.pendencias(ligada=True) == []  # transitório: só log
    relogio.agora = AGORA + timedelta(minutes=1)
    falsos.erro_publicar = None
    assert agenda.passo()["run_id"] == r2


def test_passo_nunca_levanta(db, settings, monkeypatch):
    falsos = FalsosAgenda()
    _estado_fluxo(db, "aprovado")
    _liberadas(db, settings, 1)
    agenda = _agenda(db, settings, falsos)

    def quebra():
        raise OSError("banco")

    monkeypatch.setattr(agenda, "reconciliar", quebra)
    assert agenda.passo() is None
    assert falsos.tentativas_publicar == []


def test_publicacao_ilegivel_nao_e_candidata(db, settings):
    _estado_fluxo(db, "aprovado")
    (r1,) = _liberadas(db, settings, 1)
    (_dir(settings, r1) / "video" / "publicacao.json").write_text("{lixo", encoding="utf-8")
    assert _agenda(db, settings, FalsosAgenda()).candidatos() == []


def test_visao(db, settings):
    _estado_fluxo(db, "aprovado")
    (r1,) = _liberadas(db, settings, 1)
    visao = _agenda(db, settings, FalsosAgenda()).visao(ligada=False, suspensa="pausada")
    assert visao["ligada"] is False and visao["suspensa"] == "pausada"
    assert visao["hora_publicacao"] == 18 and visao["fuso"] == "America/Sao_Paulo"
    assert [i["run_id"] for i in visao["itens"]] == [r1] and visao["pendencias"] == []
    assert json.dumps(visao)  # pronto para a rota


# --- a thread da Agenda (`AgendaPublicacaoMente`) ---------------------------------------------

ANTES = "UC" + "a" * 22  # ordena antes de C em `ativas()`
DEPOIS = "UC" + "z" * 22


def _mente(db, canal, *, ligada=False, pausada=False):
    repo = MenteRepository(db)
    repo.ativar(canal, CONTA)
    if ligada:
        AgendaRepository(db).ligar(canal, True, "outra")  # quem liga não é o dono
    if pausada:
        repo.pausar(canal, "outra")
    return repo


def test_varrer_so_canais_ligados_e_nao_pausados(db, settings):
    falsos = FalsosAgenda()
    _estado_fluxo(db, "aprovado")
    (r1,) = _liberadas(db, settings, 1)
    _mente(db, C, ligada=True)
    _mente(db, OUTRO)  # ativa, Agenda desligada
    repo = _mente(db, DEPOIS, ligada=True, pausada=True)
    chamados = []

    def executores_para(canal, dono):
        chamados.append((canal, dono))
        return falsos.executores()

    thread = AgendaPublicacaoMente(settings, db=db, publicador=PublicadorFalso(), executores_para=executores_para)
    feitos = thread.varrer(AGORA)

    assert chamados == [(C, CONTA)]  # a credencial do dono, não a de quem ligou
    assert falsos.tentativas_publicar == [r1]
    assert feitos == [{"canal": C, "run_id": r1, "publicar_em": AMANHA_18.isoformat(), "codigo": None}]

    repo.retomar(DEPOIS, "outra")
    chamados.clear()
    thread.varrer(AGORA + timedelta(minutes=1))
    assert chamados == [(C, CONTA), (DEPOIS, CONTA)]


def test_varrer_segue_quando_um_canal_levanta(db, settings):
    falsos = FalsosAgenda()
    _estado_fluxo(db, "aprovado")
    (r1,) = _liberadas(db, settings, 1)
    _mente(db, ANTES, ligada=True)
    _mente(db, C, ligada=True)

    def executores_para(canal, dono):
        if canal == ANTES:
            raise RuntimeError("credencial")
        return falsos.executores()

    thread = AgendaPublicacaoMente(settings, db=db, publicador=PublicadorFalso(), executores_para=executores_para)
    feitos = thread.varrer(AGORA)

    assert [f["run_id"] for f in feitos] == [r1]
    assert falsos.tentativas_publicar == [r1]


def test_varrer_respeita_o_envio_em_andamento_no_publicador_da_thread(db, settings):
    """A trava de envio duplo depende do `Publicador` compartilhado chegar à `AgendaMente`."""
    falsos, publicador = FalsosAgenda(), PublicadorFalso()
    _estado_fluxo(db, "aprovado")
    r1, _r2 = _liberadas(db, settings, 2)
    _mente(db, C, ligada=True)
    thread = AgendaPublicacaoMente(settings, db=db, publicador=publicador,
                                   executores_para=lambda canal, dono: falsos.executores())
    assert [f["run_id"] for f in thread.varrer(AGORA)] == [r1]
    publicador.ativos.add(r1)  # o envio de r1 ainda corre
    assert thread.varrer(AGORA + timedelta(minutes=1)) == []
    assert falsos.tentativas_publicar == [r1]


def test_varrer_sem_executores_usa_os_reais_com_o_publicador_compartilhado(db, settings, monkeypatch):
    import forge.services.mente_canal_agenda as modulo

    falsos, publicador, recebidos = FalsosAgenda(), PublicadorFalso(), []

    def reais(db_, settings_, canal, dono, *, publicador=None):
        recebidos.append((canal, dono, publicador))
        return falsos.executores()

    monkeypatch.setattr(modulo, "executores_reais", reais)
    _mente(db, C, ligada=True)
    AgendaPublicacaoMente(settings, db=db, publicador=publicador).varrer(AGORA)
    assert recebidos == [(C, CONTA, publicador)]


def test_varrer_usa_as_settings_efetivas(db, settings):
    falsos = FalsosAgenda()
    _estado_fluxo(db, "aprovado")
    (r1,) = _liberadas(db, settings, 1)
    _mente(db, C, ligada=True)
    efetivas = settings.model_copy(update={"mente_canal_hora_publicacao": 20})
    thread = AgendaPublicacaoMente(settings, db=db, publicador=PublicadorFalso(),
                                   modelos=SimpleNamespace(settings=lambda: efetivas),
                                   executores_para=lambda canal, dono: falsos.executores())
    [feito] = thread.varrer(AGORA)
    assert feito["publicar_em"] == datetime(2026, 11, 28, 20, tzinfo=SP).isoformat()


def test_acordares_seguidos_viram_uma_passada(db, settings):
    thread = AgendaPublicacaoMente(settings, db=db)
    primeira, soltar, segunda = threading.Event(), threading.Event(), threading.Event()
    passadas, ao_mesmo_tempo, maximo = [], [0], [0]
    trava = threading.Lock()

    def varrer(agora):
        with trava:
            ao_mesmo_tempo[0] += 1
            maximo[0] = max(maximo[0], ao_mesmo_tempo[0])
            passadas.append(agora)
            n = len(passadas)
        if n == 1:
            primeira.set()
            soltar.wait(2)
        else:
            segunda.set()
        with trava:
            ao_mesmo_tempo[0] -= 1
        return []

    thread.varrer = varrer
    thread.start()
    thread.acordar()
    assert primeira.wait(2)
    thread.acordar()
    thread.acordar()
    soltar.set()
    assert segunda.wait(2)
    thread.parar()
    thread.join(2)
    assert not thread.is_alive()
    assert len(passadas) == 2 and maximo[0] == 1
    assert thread.name == "agenda-publicacao-mente" and thread.daemon


def test_falha_da_passada_nao_mata_a_thread(db, settings):
    thread = AgendaPublicacaoMente(settings, db=db)
    passadas, primeira, soltar, segunda = [], threading.Event(), threading.Event(), threading.Event()

    def varrer(agora):
        passadas.append(agora)
        if len(passadas) == 1:
            primeira.set()
            soltar.wait(2)
            raise RuntimeError("banco")
        segunda.set()
        return []

    thread.varrer = varrer
    thread.start()
    thread.acordar()
    assert primeira.wait(2)
    thread.acordar()  # chega durante a passada que vai levantar
    soltar.set()
    assert segunda.wait(2)
    thread.parar()
    thread.join(2)
    assert not thread.is_alive()
