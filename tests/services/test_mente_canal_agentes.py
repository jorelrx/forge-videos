from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from langchain_core.messages import HumanMessage
from structlog.testing import capture_logs

from forge.infrastructure.config import Settings
from forge.repositories.mente_canal import MenteRepository
from forge.repositories.mente_canal_estudos import EstudosRepository
from forge.prompts.loader import load_prompt
from forge.services.mente_canal import PEDIDO_COM_TEMA, PROMPT_SESSAO, _mensagens
from forge.services.mente_canal_agentes import _causa_da_falta, contexto_da_sessao, regra_de_termino
from forge.services.mente_canal_estudos import EstudosMente
from forge.services.mente_canal_plano import PlanoMente

CANAL = "UC1"
FUSO = ZoneInfo("America/Sao_Paulo")
AGORA = datetime(2026, 12, 7, 15, 0, tzinfo=UTC)  # segunda-feira
HOJE = AGORA.astimezone(FUSO).date()


@pytest.fixture
def repo(db):
    return MenteRepository(db)


@pytest.fixture
def settings(tmp_path):
    return Settings(_env_file=None, studio_runs_dir=tmp_path / "runs")


def _sessao(repo, tipo, *, estado=None, resultado=None, erro=None):
    sid, _ = repo.enfileirar_sessao(CANAL, tipo, "dono", "m", agora=AGORA)
    if estado:
        with repo.db.transaction(immediate=True) as conn:
            conn.execute(
                "UPDATE mente_canal_sessoes SET estado=?, resultado=?, erro_codigo=?, terminada_em=? "
                "WHERE id=?", (estado, resultado, erro, AGORA.isoformat(), sid))
    return sid


def _contexto(db, repo, settings, tipo, sid, **kw):
    plano = PlanoMente(db, settings, CANAL, dono="dono", sessao_id=sid, agora=lambda: AGORA)
    return contexto_da_sessao(
        tipo, repo=repo, estudos_repo=EstudosRepository(db), canal=CANAL, sessao_id=sid,
        hoje=HOJE, fuso=FUSO, plano=kw.pop("plano", plano), agora=AGORA, **kw)


def test_produtor_nao_recebe_experimentos_nem_referencias(db, repo, settings):
    sid = _sessao(repo, "produtor")
    c = _contexto(db, repo, settings, "produtor", sid)
    assert {"hoje", "notas", "ultimo_relatorio", "licoes", "decisoes_pendentes",
            "recusas_recentes", "uso_semana"} <= set(c)
    assert not {"experimentos", "rebaixamentos_recentes", "referencias", "fatia",
                "trabalho_de_short", "resultados_do_dia", "pedido"} & set(c)


def test_shorts_nao_recebe_licoes(db, repo, settings):
    sid = _sessao(repo, "shorts")
    c = _contexto(db, repo, settings, "shorts", sid)
    assert c["trabalho_de_short"] == {"acao": "nada", "motivo": "sem_longo_concluido"}
    assert "uso_semana" in c
    assert not {"licoes", "ultimo_relatorio", "referencias", "experimentos"} & set(c)


def test_estudos_recebe_fatia(db, repo, settings):
    sid = _sessao(repo, "estudos")
    EstudosRepository(db).salvar_referencia(
        CANAL, "UC" + "a" * 22, titulo="Ref", handle=None, estado="lista", origem="criador",
        origem_detalhe=None, conta=None)
    estudos = EstudosMente(
        EstudosRepository(db), None, CANAL, sessao_id=sid, orcamento=None, settings=settings,
        agora=lambda: AGORA)
    c = _contexto(db, repo, settings, "estudos", sid, estudos=estudos)
    assert c["fatia"]["tipo"] == "canal" and c["fatia"]["titulo"] == "Ref"
    assert "licoes" in c and "referencias" in c
    assert not {"experimentos", "decisoes_pendentes", "uso_semana"} & set(c)


def test_experimentos_recebe_experimentos_e_rebaixamentos(db, repo, settings):
    sid = _sessao(repo, "experimentos")
    c = _contexto(db, repo, settings, "experimentos", sid)
    assert {"experimentos", "rebaixamentos_recentes", "licoes"} <= set(c)
    assert not {"referencias", "uso_semana", "ultimo_relatorio"} & set(c)


def test_analista_recebe_resultados_do_dia_e_todas_as_notas(db, repo, settings):
    produtor = _sessao(repo, "produtor", estado="concluida", resultado="Gerei o vídeo.")
    estudos = _sessao(repo, "estudos")
    repo.gravar_nota(CANAL, produtor, "nota do produtor")
    repo.gravar_nota(CANAL, estudos, "nota dos estudos")
    analista = _sessao(repo, "analista")
    c = _contexto(db, repo, settings, "analista", analista)
    assert {n["texto"] for n in c["notas"]} == {"nota do produtor", "nota dos estudos"}
    assert {n["agente"] for n in c["notas"]} == {"produtor", "estudos"}
    por_agente = {r["agente"]: r for r in c["resultados_do_dia"]}
    assert por_agente["produtor"]["resultado"] == "Gerei o vídeo."
    assert por_agente["produtor"]["estado"] == "concluida"
    assert "analista" not in por_agente  # a própria sessão não aparece
    assert c["dia_de_experimentos"] is False
    assert {"ultimo_relatorio", "experimentos", "uso_semana"} <= set(c)
    assert "rebaixamentos_recentes" not in c and "licoes" not in c


def test_dia_de_experimentos_no_domingo(db, repo, settings):
    sid = _sessao(repo, "analista")
    plano = PlanoMente(db, settings, CANAL, dono="dono", sessao_id=sid, agora=lambda: AGORA)
    c = contexto_da_sessao(
        "analista", repo=repo, estudos_repo=EstudosRepository(db), canal=CANAL, sessao_id=sid,
        hoje=datetime(2026, 12, 6).date(), fuso=FUSO, plano=plano, agora=AGORA)
    assert c["dia_de_experimentos"] is True


def test_agentes_leem_so_as_proprias_notas(db, repo, settings):
    produtor = _sessao(repo, "produtor", estado="concluida")
    estudos = _sessao(repo, "estudos", estado="concluida")
    repo.gravar_nota(CANAL, produtor, "do produtor")
    repo.gravar_nota(CANAL, estudos, "dos estudos")
    novo = _sessao(repo, "shorts")
    assert _contexto(db, repo, settings, "shorts", novo)["notas"] == []
    pedido = _sessao(repo, "pedido_video")
    textos = [n["texto"] for n in _contexto(db, repo, settings, "pedido_video", pedido)["notas"]]
    assert textos == ["do produtor"]


def test_pedido_recebe_o_tema(db, repo, settings):
    sid, _ = repo.enfileirar_sessao(CANAL, "pedido_video", "dono", "m", agora=AGORA,
                                    mensagem=PEDIDO_COM_TEMA + "o sol")
    c = _contexto(db, repo, settings, "pedido_video", sid)
    assert c["pedido"] == {"tema": "o sol", "indicacao_id": None}
    assert "ultimo_relatorio" in c and "experimentos" not in c


def _indicacao(db, tema, *, eixo="autoconhecimento", familia="nova", autores=("A0", "A1", "A2"), origem="estudo"):
    from forge.repositories.mente_canal_indicacoes import IndicacoesRepository
    from forge.services.acervo import Passagem

    passagens = [Passagem(path=f"{tema}/{i}", book_id=i, book_title=f"L{i}", authors=[a], text="t")
                 for i, a in enumerate(autores)]
    verificacao = {"consultas": ["c"], "livros": [], "autores": {}, "autores_principais": [],
                   "passagens": [p.model_dump() for p in passagens], "verificada_em": AGORA.isoformat()}
    return IndicacoesRepository(db).criar(
        CANAL, origem=origem, tema=tema, evidencia={}, verificacao=verificacao, novidade=None, eixo=eixo,
        familia=familia, sessao_id=None, agente="estudos", agora=AGORA)


def _familia_travada(db, familia="trabalho"):
    from forge.repositories.mente_canal_variedade import FamiliasRepository
    from forge.services.control_plane import ControlPlaneService

    with db.transaction(immediate=True) as conn:
        _, run = ControlPlaneService.enfileirar(
            conn, tema="t", tese=None, priority=50,
            config_snapshot={"variedade": {"eixo": "estoicismo", "autores": {}}},
            workflow_version=1, git_commit="x", canal_id=CANAL)
        conn.execute("UPDATE runs SET status='completed', created_at=? WHERE id=?",
                     ((AGORA - timedelta(days=1)).isoformat(), run.id))
    FamiliasRepository(db).gravar(CANAL, {run.id: familia})


def test_contexto_do_produtor_traz_indicacoes_liberadas(db, repo, settings):
    _familia_travada(db)
    livre = _indicacao(db, "Livre")
    _indicacao(db, "Travada", familia="trabalho")
    sid = _sessao(repo, "produtor")
    c = _contexto(db, repo, settings, "produtor", sid)
    assert [i["id"] for i in c["indicacoes"]["indicacoes"]] == [livre]
    assert c["indicacoes"]["abertas"] == 2 and c["indicacoes"]["travadas"] == 1
    assert "trava" not in c["indicacoes"]["indicacoes"][0]
    pedido = _sessao(repo, "pedido_video")
    assert [i["id"] for i in _contexto(db, repo, settings, "pedido_video", pedido)["indicacoes"]["indicacoes"]] == [livre]


def test_contexto_do_estudos_traz_as_abertas_com_trava(db, repo, settings):
    _familia_travada(db)
    _indicacao(db, "Livre")
    _indicacao(db, "Travada", familia="trabalho")
    for agente in ("estudos", "analista"):
        sid = _sessao(repo, agente)
        itens = {i["tema"]: i for i in _contexto(db, repo, settings, agente, sid)["indicacoes"]["indicacoes"]}
        assert set(itens) == {"Livre", "Travada"}, agente
        assert itens["Livre"]["trava"] is None
        assert itens["Travada"]["trava"]["codigo"] == "familia_repetida"


def test_contexto_das_indicacoes_limita(db, repo, settings, monkeypatch):
    chamadas = []
    monkeypatch.setattr(PlanoMente, "quadro_de_indicacoes",
                        lambda self, liberadas=True, limite=10: chamadas.append((liberadas, limite)) or {})
    for agente in ("produtor", "estudos", "analista"):
        _contexto(db, repo, settings, agente, _sessao(repo, agente))
    assert chamadas == [(True, 10), (False, 20), (False, 20)]


def test_shorts_nao_recebe_indicacoes(db, repo, settings):
    _indicacao(db, "Livre")
    for agente in ("shorts", "experimentos"):
        assert "indicacoes" not in _contexto(db, repo, settings, agente, _sessao(repo, agente)), agente


def test_quadro_que_falha_nao_derruba_o_contexto(db, repo, settings, monkeypatch):
    def quebra(self, **kw):
        raise RuntimeError("banco")

    monkeypatch.setattr(PlanoMente, "quadro_de_indicacoes", quebra)
    with capture_logs() as logs:
        c = _contexto(db, repo, settings, "produtor", _sessao(repo, "produtor"))
    assert "indicacoes" not in c and "uso_semana" in c
    assert any(l.get("bloco") == "indicacoes" for l in logs)


@pytest.mark.parametrize("tipo", ["ciclo_diario", "ciclo_semanal", "ciclo_manual", "conversa"])
def test_tipo_sem_agente_nao_tem_contexto(db, repo, settings, tipo):
    # Os legados ficam só legíveis no Histórico; a conversa vai só com o histórico dela.
    sid = _sessao(repo, "produtor")  # uma sessão qualquer: o tipo passado é o que decide
    with pytest.raises(ValueError, match="contexto de agente"):
        _contexto(db, repo, settings, tipo, sid)


def test_mensagens_delega_o_contexto(db, repo, settings):
    sid = _sessao(repo, "shorts")
    plano = PlanoMente(db, settings, CANAL, dono="dono", sessao_id=sid, agora=lambda: AGORA)
    msgs = _mensagens(repo, EstudosRepository(db), CANAL, "dono", sid, "shorts", HOJE, None, plano,
                      None, AGORA, FUSO)
    humana = next(m for m in msgs if isinstance(m, HumanMessage))
    assert humana.content.startswith(load_prompt("mente_canal_agente_shorts") + "\n\n")
    assert "trabalho_de_short" in humana.content and "licoes" not in humana.content


# --- prompts e regra de término ------------------------------------------------


def test_prompt_sessao_cobre_agentes_e_pedido_e_nao_os_legados():
    for agente in ("produtor", "shorts", "estudos", "experimentos", "analista"):
        assert PROMPT_SESSAO[agente] == f"mente_canal_agente_{agente}"
    assert PROMPT_SESSAO["pedido_video"] == "mente_canal_pedido_video"
    assert set(PROMPT_SESSAO) == {"produtor", "shorts", "estudos", "experimentos", "analista", "pedido_video"}
    for nome in ("mente_canal_ciclo_diario", "mente_canal_ciclo_semanal", "mente_canal_ciclo_manual"):
        with pytest.raises(FileNotFoundError):
            load_prompt(nome)


def test_prompts_dos_agentes_existem_e_citam_o_termino():
    from forge.services.mente_canal_ferramentas import FERRAMENTAS_AGENTE

    textos = {a: load_prompt(f"mente_canal_agente_{a}") for a in FERRAMENTAS_AGENTE}
    for agente, texto in textos.items():
        assert "## Como terminar" in texto, agente
        # Nada de relatório fora do Analista.
        assert ("emitir_relatorio" in texto) == (agente == "analista"), agente
    produtor = textos["produtor"]
    for termo in ("estado_variedade", "origem", "verificar_tema", "eixo", "gerar_video", "vídeo do dia",
                  "agendar_publicacao", "sustentado: true", "variedade.liberada: true", "reserva",
                  "limite_verificacoes", "limite_julgamentos", "200 caracteres", "exatamente o mesmo"):
        assert termo in produtor, termo
    assert "passe à reserva antes de esgotar as verificações" in produtor
    assert "aprovar_short" not in produtor and "atualizar_placar" not in produtor
    analista = textos["analista"]
    assert "resultados_do_dia" in analista and "exatamente uma vez" in analista
    assert "dia_de_experimentos" in analista
    assert "trabalho_de_short" in textos["shorts"]
    assert "fatia" in textos["estudos"] and "registrar_analise" in textos["estudos"]
    assert "registrar_licao" in textos["estudos"]
    experimentos = textos["experimentos"]
    assert "atualizar_placar" in experimentos and "placar_experimentos" in experimentos
    assert "criar_fluxo" in experimentos and "propor_promocao" in experimentos


def test_prompts_qualificam_ferramentas_que_podem_faltar():
    # `atualizar_placar` depende do Analytics; `buscar_videos` e `ler_comentarios`, da coleta aberta.
    import re

    for nome, ferramentas in (
        ("analista", ("atualizar_placar",)),
        ("experimentos", ("atualizar_placar",)),
        ("estudos", ("buscar_videos", "ler_comentarios")),
    ):
        texto = load_prompt(f"mente_canal_agente_{nome}")
        for ferramenta in ferramentas:
            assert re.search(rf"`{ferramenta}`[^.]*quando existir", texto), (nome, ferramenta)


def test_sistema_manda_fazer_so_a_tarefa_da_sessao():
    assert ("Numa sessão de agente, faça só a tarefa do prompt da sessão; o resto é de outro agente."
            in load_prompt("mente_canal_sistema"))


def _plano_falso(**kw):
    return SimpleNamespace(video_do_dia_pendente=lambda: kw.get("pendente", False),
                           trabalho_de_short=lambda: kw.get("trabalho", {"acao": "nada"}))


def _estudos_falso(fatia):
    return SimpleNamespace(fatia_do_dia=lambda: fatia)


def _regra(repo, tipo, sid, plano=None, estudos=None):
    return regra_de_termino(tipo, repo=repo, canal=CANAL, sessao_id=sid,
                            plano=plano or _plano_falso(), estudos=estudos)


def test_produtor_sem_video_falha_com_causa(repo):
    sid = _sessao(repo, "produtor")
    repo.adicionar_passo(sid, "verificar_tema", {}, {"recusado": "familia_repetida", "mensagem": "m"},
                         "recusado", 1)
    estado, codigo, erro = _regra(repo, "produtor", sid, _plano_falso(pendente=True))
    assert (estado, codigo) == ("falhou", "sem_video_do_dia")
    assert "familia_repetida" in erro


def test_produtor_com_meta_cumprida_conclui(repo):
    sid = _sessao(repo, "produtor")
    assert _regra(repo, "produtor", sid, _plano_falso(pendente=False)) is None


def test_pedido_e_conversa_sem_regra(repo):
    sid = _sessao(repo, "produtor")
    for tipo in ("pedido_video", "conversa"):
        assert _regra(repo, tipo, sid, _plano_falso(pendente=True)) is None


def test_shorts_sem_trabalho_conclui(repo):
    sid = _sessao(repo, "shorts")
    plano = _plano_falso(trabalho={"acao": "nada", "motivo": "short_de_hoje"})
    assert _regra(repo, "shorts", sid, plano) is None


def test_shorts_com_trabalho_e_nada_feito_falha_sem_short(repo):
    sid = _sessao(repo, "shorts")
    plano = _plano_falso(trabalho={"acao": "aprovar_proposta", "run_id": "r1"})
    repo.adicionar_passo(sid, "aprovar_short", {}, {"recusado": "lote_desatualizado", "mensagem": "m"},
                         "recusado", 1)
    estado, codigo, erro = _regra(repo, "shorts", sid, plano)
    assert (estado, codigo) == ("falhou", "sem_short")
    assert "lote_desatualizado" in erro and "aprovar_proposta" in erro


def test_shorts_com_passo_ok_conclui_mesmo_com_trabalho(repo):
    sid = _sessao(repo, "shorts")
    repo.adicionar_passo(sid, "gerar_shorts_derivados", {}, {"lote_id": "l"}, "ok", 1)
    plano = _plano_falso(trabalho={"acao": "gerar_lote", "run_id": "r2"})
    assert _regra(repo, "shorts", sid, plano) is None


def test_estudos_todas_recusadas_falha_sem_estudo(repo):
    sid = _sessao(repo, "estudos")
    repo.adicionar_passo(sid, "estudar_canal", {}, {"recusado": "cota_busca_esgotada", "mensagem": "m"},
                         "recusado", 1)
    estado, codigo, erro = _regra(repo, "estudos", sid, estudos=_estudos_falso({"tipo": "canal"}))
    assert (estado, codigo) == ("falhou", "sem_estudo")
    assert "cota_busca_esgotada" in erro


def test_estudos_sem_fatia_conclui(repo):
    sid = _sessao(repo, "estudos")
    assert _regra(repo, "estudos", sid, estudos=_estudos_falso({"tipo": "nada"})) is None
    # Sem estudos na sessão (sem cliente do YouTube) não há fatia a cobrar.
    assert _regra(repo, "estudos", sid, estudos=None) is None


def test_estudos_com_analise_registrada_conclui(repo):
    sid = _sessao(repo, "estudos")
    repo.adicionar_passo(sid, "registrar_analise", {}, {"gravada": True}, "ok", 1)
    assert _regra(repo, "estudos", sid, estudos=_estudos_falso({"tipo": "videos"})) is None


def test_shorts_e_estudos_julgam_pelo_bloco_do_inicio(repo):
    # O bloco guardado no início vence o recálculo do fim (F2-R6).
    sid = _sessao(repo, "shorts")
    agora_tem = _plano_falso(trabalho={"acao": "gerar_lote", "run_id": "r1"})
    inicio = {"trabalho_de_short": {"acao": "nada", "motivo": "sem_longo_concluido"}}
    assert regra_de_termino("shorts", repo=repo, canal=CANAL, sessao_id=sid, plano=agora_tem,
                            estudos=None, contexto=inicio) is None
    sid = _sessao(repo, "estudos")
    assert regra_de_termino("estudos", repo=repo, canal=CANAL, sessao_id=sid, plano=None,
                            estudos=_estudos_falso({"tipo": "canal"}),
                            contexto={"fatia": {"tipo": "nada"}}) is None
    # E o contrário: o início viu trabalho, o fim já não vê; a sessão que não fez nada falha.
    estado, codigo, _ = regra_de_termino(
        "estudos", repo=repo, canal=CANAL, sessao_id=sid, plano=None,
        estudos=_estudos_falso({"tipo": "nada"}), contexto={"fatia": {"tipo": "videos"}})
    assert (estado, codigo) == ("falhou", "sem_estudo")


def test_sem_bloco_do_inicio_recalcula_no_fim(repo):
    # O bloco que falhou ao calcular no início não está no contexto: o fim recalcula.
    sid = _sessao(repo, "shorts")
    plano = _plano_falso(trabalho={"acao": "gerar_lote", "run_id": "r1"})
    estado, codigo, _ = regra_de_termino("shorts", repo=repo, canal=CANAL, sessao_id=sid, plano=plano,
                                         estudos=None, contexto={"hoje": "2026-12-07"})
    assert (estado, codigo) == ("falhou", "sem_short")


def test_regra_de_termino_que_levanta_loga_sessao_e_mensagem(repo):
    sid = _sessao(repo, "shorts")

    def quebra():
        raise RuntimeError("banco travado")

    plano = SimpleNamespace(trabalho_de_short=quebra)
    with capture_logs() as logs:
        assert _regra(repo, "shorts", sid, plano) is None
    falha = next(x for x in logs if x["event"] == "mente_canal_regra_de_termino_falhou")
    assert falha["sessao_id"] == sid and falha["erro"] == "banco travado"
    assert falha["regra"] == "trabalho_de_short" and falha["tipo_erro"] == "RuntimeError"


def test_experimentos_sem_placar_falha(repo):
    sid = _sessao(repo, "experimentos")
    repo.adicionar_passo(sid, "atualizar_placar", {}, {"recusado": "reconectar", "mensagem": "m"},
                         "recusado", 1)
    estado, codigo, _ = _regra(repo, "experimentos", sid)
    assert (estado, codigo) == ("falhou", "sem_placar")
    repo.adicionar_passo(sid, "placar_experimentos", {}, {"versoes": []}, "ok", 1)
    assert _regra(repo, "experimentos", sid) is None


def test_analista_sem_relatorio_falha(repo):
    from forge.domain.mente_canal import Relatorio

    anterior = _sessao(repo, "analista", estado="concluida")
    repo.gravar_relatorio(CANAL, anterior, Relatorio(resumo="r", achados=[]))
    sid = _sessao(repo, "analista")
    estado, codigo, _ = _regra(repo, "analista", sid)
    assert (estado, codigo) == ("falhou", "sem_relatorio")
    repo.gravar_relatorio(CANAL, sid, Relatorio(resumo="r", achados=[]))
    assert _regra(repo, "analista", sid) is None


@pytest.mark.parametrize("tipo", ["ciclo_diario", "ciclo_semanal", "ciclo_manual"])
def test_legados_nao_tem_regra_de_termino(repo, tipo):
    # Nada cria nem roda um `ciclo_*`: sem relatório e com o vídeo do dia pendente, nada é cobrado.
    sid = _sessao(repo, "produtor")
    assert _regra(repo, tipo, sid, _plano_falso(pendente=True)) is None


def test_causa_autor_descartado_em_verificacao_nao_sustentada(repo):
    from forge.domain.mente_canal_plano import VerificarTema
    from forge.services.mente_canal_execucao import Ferramenta, executar_ferramenta

    sid = _sessao(repo, "produtor")
    saida = {"tema": "Tema", "passagens": [{"path": f"l/{i}", "trecho": "x" * 300} for i in range(2)],
             "recebidas": 12, "aprovadas": 2, "descartadas_por_autor": 9, "juiz": "aplicado",
             "fontes_distintas": 2, "minimo": 3, "sustentado": False}
    ferramentas = {"verificar_tema": Ferramenta("verificar_tema", "d", VerificarTema, lambda e: saida)}
    executar_ferramenta(repo, sid, ferramentas, "verificar_tema",
                        {"tema": "Tema", "eixo": "estoicismo", "consultas": ["a b c"]})
    causa = _causa_da_falta(repo, CANAL, sid, frozenset({"verificar_tema", "gerar_video"}), None)
    assert "autor_repetido" in causa and "descartadas" in causa
    # Sem descarte por autor, a falta de sustentação não é causa de regra.
    outra = _sessao(repo, "estudos")
    repo.adicionar_passo(outra, "verificar_tema", {}, {**saida, "descartadas_por_autor": 0}, "ok", 1)
    assert _causa_da_falta(repo, CANAL, outra, frozenset({"verificar_tema"}), None) == ""


def test_causa_filtra_pelos_codigos(repo):
    sid = _sessao(repo, "produtor")
    repo.adicionar_passo(sid, "gerar_video", {}, {"recusado": "fluxo_desconhecido", "mensagem": "m"},
                         "recusado", 1)
    assert _causa_da_falta(repo, CANAL, sid, frozenset({"gerar_video"}), frozenset({"eixo_repetido"})) == ""
    assert "fluxo_desconhecido" in _causa_da_falta(repo, CANAL, sid, frozenset({"gerar_video"}), None)
