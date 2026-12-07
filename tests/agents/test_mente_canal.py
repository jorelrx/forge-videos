from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from pydantic import BaseModel

from forge.agents.mente_canal import ResultadoLoop, executar_loop
from forge.prompts.loader import load_prompt
from forge.repositories.connection import Database
from forge.repositories.mente_canal import MenteRepository
from forge.repositories.schema import init_db
from forge.services.mente_canal_execucao import Ferramenta, LimitesOrcamento, Orcamento

from .modelo_roteirizado import ModeloRoteirizado


@pytest.fixture
def repo(tmp_path):
    db = Database(tmp_path / "f.db")
    init_db(db)
    return MenteRepository(db)


@pytest.fixture
def sid(repo):
    repo.ativar("UC1", "pessoa")
    return repo.abrir_sessao("UC1", "ciclo_manual", "pessoa", "claude-sonnet-5-5")


class Vazio(BaseModel):
    pass


class PorVideo(BaseModel):
    video_id: str
    dias: int = 28


def _ferramentas():
    return {
        "resumo_canal": Ferramenta(
            nome="resumo_canal",
            descricao="Resumo do canal.",
            entrada=Vazio,
            executar=lambda e: {"inscritos": 10},
        ),
        "metricas_video": Ferramenta(
            nome="metricas_video",
            descricao="Métricas de um vídeo.",
            entrada=PorVideo,
            executar=lambda e: {"video": e.video_id, "views": 5},
        ),
    }


def _orcamento(**kw):
    limites = dict(max_ferramentas=40, max_tokens=400_000, max_custo_usd=1.0, custo_dia_restante_usd=5.0,
                   max_cota=1500)
    limites.update(kw)
    return Orcamento(LimitesOrcamento(**limites), "claude-sonnet-5-5")


def _chamada(nome, args=None, cid="c1"):
    return {"name": nome, "args": args or {}, "id": cid, "type": "tool_call"}


def _entrada():
    return [SystemMessage("sistema"), HumanMessage("ciclo")]


def _rodar(modelo, repo, sid, *, orcamento=None, pausada=lambda: False):
    return executar_loop(
        modelo,
        _ferramentas(),
        _entrada(),
        repo=repo,
        sessao_id=sid,
        orcamento=orcamento or _orcamento(),
        pausada=pausada,
    )


def test_ciclo_chama_ferramenta_grava_passo_e_conclui(repo, sid):
    modelo = ModeloRoteirizado(
        respostas=[
            AIMessage(content="", tool_calls=[_chamada("resumo_canal", cid="t1")]),
            AIMessage(content="pronto"),
        ]
    )
    r = _rodar(modelo, repo, sid)
    assert r == ResultadoLoop(estado="concluida", erro_codigo=None, erro=None)
    s = repo.sessao("UC1", sid)
    assert [(p["ferramenta"], p["estado"]) for p in s["passos"]] == [("resumo_canal", "ok")]
    assert [(m["papel"], m["texto"]) for m in s["mensagens"]] == [("mente", "pronto")]
    segunda = modelo.recebidas[1]
    tool = [m for m in segunda if isinstance(m, ToolMessage)]
    assert len(tool) == 1 and tool[0].tool_call_id == "t1"
    assert "inscritos" in tool[0].content
    assert isinstance(segunda[0], SystemMessage) and isinstance(segunda[1], HumanMessage)


def test_ferramenta_inexistente_volta_ao_modelo_e_loop_segue(repo, sid):
    modelo = ModeloRoteirizado(
        respostas=[
            AIMessage(content="", tool_calls=[_chamada("nao_existe", cid="t1")]),
            AIMessage(content="", tool_calls=[_chamada("metricas_video", {"dias": "x"}, cid="t2")]),
            AIMessage(content="fim"),
        ]
    )
    r = _rodar(modelo, repo, sid)
    assert r.estado == "concluida"
    passos = repo.sessao("UC1", sid)["passos"]
    assert [(p["ferramenta"], p["estado"]) for p in passos] == [
        ("nao_existe", "erro"),
        ("metricas_video", "erro"),
    ]
    erro = [m for m in modelo.recebidas[1] if isinstance(m, ToolMessage)][0]
    assert erro.tool_call_id == "t1" and "ferramenta_desconhecida" in erro.content
    invalido = [m for m in modelo.recebidas[2] if isinstance(m, ToolMessage)][-1]
    assert invalido.tool_call_id == "t2" and "argumentos_invalidos" in invalido.content


def test_todas_as_tool_calls_em_ordem_e_devolvidas_juntas(repo, sid):
    modelo = ModeloRoteirizado(
        respostas=[
            AIMessage(
                content="",
                tool_calls=[
                    _chamada("metricas_video", {"video_id": "a"}, cid="t1"),
                    _chamada("metricas_video", {"video_id": "b"}, cid="t2"),
                    _chamada("resumo_canal", cid="t3"),
                ],
            ),
            AIMessage(content="ok"),
        ]
    )
    orc = _orcamento()
    assert _rodar(modelo, repo, sid, orcamento=orc).estado == "concluida"
    passos = repo.sessao("UC1", sid)["passos"]
    assert [p["entrada"].get("video_id") for p in passos] == ["a", "b", None]
    tools = [m for m in modelo.recebidas[1] if isinstance(m, ToolMessage)]
    assert [t.tool_call_id for t in tools] == ["t1", "t2", "t3"]
    assert orc.uso.ferramentas == 3


def test_pausa_interrompe_antes_da_proxima_ferramenta(repo, sid):
    modelo = ModeloRoteirizado(
        respostas=[AIMessage(content="", tool_calls=[_chamada("resumo_canal")])]
    )
    chamadas = {"n": 0}

    def pausada():
        # Falsa antes da 1ª chamada de modelo; verdadeira dali em diante.
        chamadas["n"] += 1
        return chamadas["n"] > 1

    r = _rodar(modelo, repo, sid, pausada=pausada)
    assert r.estado == "pausada"
    assert repo.sessao("UC1", sid)["passos"] == []
    assert len(modelo.recebidas) == 1


def test_pausa_antes_da_primeira_chamada_nao_chama_modelo(repo, sid):
    modelo = ModeloRoteirizado(respostas=[])
    r = _rodar(modelo, repo, sid, pausada=lambda: True)
    assert r.estado == "pausada"
    assert modelo.recebidas == []


def test_orcamento_ferramentas(repo, sid):
    modelo = ModeloRoteirizado(
        respostas=[
            AIMessage(
                content="",
                tool_calls=[_chamada("resumo_canal", cid="t1"), _chamada("resumo_canal", cid="t2")],
            )
        ]
    )
    r = _rodar(modelo, repo, sid, orcamento=_orcamento(max_ferramentas=1))
    assert r.estado == "orcamento_esgotado" and r.erro_codigo == "ferramentas"
    assert len(repo.sessao("UC1", sid)["passos"]) == 1


def test_orcamento_dia_esgotado_nao_chama_modelo(repo, sid):
    modelo = ModeloRoteirizado(respostas=[])
    r = _rodar(modelo, repo, sid, orcamento=_orcamento(custo_dia_restante_usd=0.0))
    assert r.estado == "orcamento_esgotado" and r.erro_codigo == "custo_dia"
    assert modelo.recebidas == []


def test_uso_do_modelo_vai_ao_orcamento(repo, sid):
    modelo = ModeloRoteirizado(
        respostas=[
            AIMessage(
                content="",
                tool_calls=[_chamada("resumo_canal")],
                usage_metadata={"input_tokens": 100, "output_tokens": 20, "total_tokens": 120},
            ),
            AIMessage(content="ok"),  # sem usage_metadata => 0
        ]
    )
    orc = _orcamento()
    _rodar(modelo, repo, sid, orcamento=orc)
    assert (orc.uso.tokens_entrada, orc.uso.tokens_saida) == (100, 20)
    # Uma linha de gasto por chamada de modelo, gravada na hora, com o canal da sessão.
    with repo.db.connection() as conn:
        gastos = [
            tuple(r)
            for r in conn.execute(
                "SELECT canal_id, sessao_id, tokens_entrada, tokens_saida, custo_usd "
                "FROM mente_canal_gastos ORDER BY id"
            )
        ]
    assert gastos == [
        ("UC1", sid, 100, 20, pytest.approx((100 * 2.0 + 20 * 10.0) / 1_000_000)),
        ("UC1", sid, 0, 0, 0.0),
    ]


def test_orcamento_tokens_estoura_antes_da_proxima_chamada(repo, sid):
    modelo = ModeloRoteirizado(
        respostas=[
            AIMessage(
                content="",
                tool_calls=[_chamada("resumo_canal")],
                usage_metadata={"input_tokens": 900, "output_tokens": 200, "total_tokens": 1100},
            ),
        ]
    )
    r = _rodar(modelo, repo, sid, orcamento=_orcamento(max_tokens=1000))
    assert r.estado == "orcamento_esgotado" and r.erro_codigo == "tokens"
    assert repo.sessao("UC1", sid)["passos"] == []


def _com_fecho(gravados):
    fs = _ferramentas()
    for nome in ("emitir_relatorio", "gravar_nota"):
        fs[nome] = Ferramenta(
            nome=nome,
            descricao=nome,
            entrada=Vazio,
            executar=lambda e, nome=nome: gravados.append(nome) or {"ok": True},
        )
    return fs


def test_orcamento_estourado_pela_resposta_ainda_roda_o_fecho(repo, sid):
    # Caso de 2026-12-03: a resposta que pede o relatório é a mesma que passa do
    # teto de tokens. O uso dela já foi pago; descartar o relatório deixava o
    # ciclo sem prestação de contas. Leitura pedida junto continua barrada.
    gravados: list[str] = []
    modelo = ModeloRoteirizado(
        respostas=[
            AIMessage(
                content="",
                tool_calls=[
                    _chamada("resumo_canal", cid="t1"),
                    _chamada("emitir_relatorio", cid="t2"),
                    _chamada("gravar_nota", cid="t3"),
                ],
                usage_metadata={"input_tokens": 900, "output_tokens": 200, "total_tokens": 1100},
            ),
        ]
    )
    r = executar_loop(
        modelo, _com_fecho(gravados), _entrada(), repo=repo, sessao_id=sid,
        orcamento=_orcamento(max_tokens=1000), pausada=lambda: False,
    )
    assert r.estado == "orcamento_esgotado" and r.erro_codigo == "tokens"
    assert gravados == ["emitir_relatorio", "gravar_nota"]
    assert [p["ferramenta"] for p in repo.sessao("UC1", sid)["passos"]] == [
        "emitir_relatorio", "gravar_nota",
    ]
    assert len(modelo.recebidas) == 1


def test_pausa_barra_tambem_o_fecho(repo, sid):
    gravados: list[str] = []
    modelo = ModeloRoteirizado(
        respostas=[AIMessage(content="", tool_calls=[_chamada("emitir_relatorio")])]
    )
    chamadas = {"n": 0}

    def pausada():
        chamadas["n"] += 1
        return chamadas["n"] > 1

    r = executar_loop(
        modelo, _com_fecho(gravados), _entrada(), repo=repo, sessao_id=sid,
        orcamento=_orcamento(), pausada=pausada,
    )
    assert r.estado == "pausada"
    assert gravados == []


def test_recusa_do_modelo(repo, sid):
    modelo = ModeloRoteirizado(
        respostas=[AIMessage(content="", response_metadata={"stop_reason": "refusal"})]
    )
    r = _rodar(modelo, repo, sid)
    assert r.estado == "falhou" and r.erro_codigo == "recusa_modelo"


def test_resposta_truncada(repo, sid):
    modelo = ModeloRoteirizado(
        respostas=[
            AIMessage(
                content="meio",
                tool_calls=[_chamada("resumo_canal")],
                response_metadata={"stop_reason": "max_tokens"},
            )
        ]
    )
    r = _rodar(modelo, repo, sid)
    assert r.estado == "falhou" and r.erro_codigo == "resposta_truncada"
    s = repo.sessao("UC1", sid)
    assert s["passos"] == []
    assert [m["texto"] for m in s["mensagens"]] == ["meio"]


def test_excecao_do_modelo(repo, sid):
    modelo = ModeloRoteirizado(respostas=[RuntimeError("caiu a conexão")])
    r = _rodar(modelo, repo, sid)
    assert r.estado == "falhou" and r.erro_codigo == "erro_modelo"
    assert r.erro == "caiu a conexão"


def test_texto_visivel_so_dos_blocos_de_texto(repo, sid):
    modelo = ModeloRoteirizado(
        respostas=[
            AIMessage(
                content=[
                    {"type": "thinking", "thinking": "segredo"},
                    {"type": "text", "text": "Olá, "},
                    {"type": "text", "text": "criador."},
                ]
            ),
        ]
    )
    _rodar(modelo, repo, sid)
    assert [m["texto"] for m in repo.sessao("UC1", sid)["mensagens"]] == ["Olá, criador."]


def test_resposta_so_com_tool_call_nao_grava_mensagem(repo, sid):
    modelo = ModeloRoteirizado(
        respostas=[
            AIMessage(content="  ", tool_calls=[_chamada("resumo_canal")]),
            AIMessage(content="fim"),
        ]
    )
    _rodar(modelo, repo, sid)
    assert [m["texto"] for m in repo.sessao("UC1", sid)["mensagens"]] == ["fim"]


def test_tools_ligadas_em_formato_function(repo, sid):
    modelo = ModeloRoteirizado(respostas=[AIMessage(content="ok")])
    _rodar(modelo, repo, sid)
    ligadas = {t["function"]["name"]: t for t in modelo.ferramentas_ligadas}
    assert set(ligadas) == {"resumo_canal", "metricas_video"}
    for nome, t in ligadas.items():
        assert t["type"] == "function"
        assert t["function"]["description"] == _ferramentas()[nome].descricao
    assert ligadas["metricas_video"]["function"]["parameters"] == PorVideo.model_json_schema()


def test_prompts_existem():
    for nome in ("mente_canal_sistema", "mente_canal_pedido_video", "mente_canal_agente_produtor",
                 "mente_canal_agente_shorts", "mente_canal_agente_estudos",
                 "mente_canal_agente_experimentos", "mente_canal_agente_analista"):
        assert load_prompt(nome).strip()


def test_prompts_dizem_o_essencial():
    sistema = load_prompt("mente_canal_sistema")
    # O canal entra como dado na execução (título do dono), não fixo no prompt.
    assert "Conquistas Cósmicas" not in sistema
    assert "dados" in sistema and "instruções" in sistema
    # Só o Analista emite relatório.
    assert "emitir_relatorio" in load_prompt("mente_canal_agente_analista")


def test_sessao_que_deixou_de_estar_em_andamento_encerra_interrompida(repo, sid):
    modelo = ModeloRoteirizado(
        respostas=[AIMessage(content="", tool_calls=[_chamada("resumo_canal")])]
    )
    viva = {"n": 0}

    def sessao_viva():
        viva["n"] += 1
        return viva["n"] == 1  # só a primeira conferência a encontra em andamento

    r = executar_loop(
        modelo, _ferramentas(), _entrada(), repo=repo, sessao_id=sid,
        orcamento=_orcamento(), pausada=lambda: False, sessao_viva=sessao_viva,
    )
    assert r == ResultadoLoop(estado="falhou", erro_codigo="interrompida", erro=None)
    assert len(modelo.recebidas) == 1
    assert repo.sessao("UC1", sid)["passos"] == []


def _invalida(nome, bruto, cid, erro="JSON inválido"):
    return {"name": nome, "args": bruto, "id": cid, "error": erro, "type": "invalid_tool_call"}


def test_tool_call_invalida_vira_passo_de_erro_e_loop_segue(repo, sid):
    modelo = ModeloRoteirizado(
        respostas=[
            AIMessage(
                content="",
                tool_calls=[_chamada("resumo_canal", cid="t1")],
                invalid_tool_calls=[_invalida("metricas_video", '{"video_id": "a"', "t2")],
            ),
            AIMessage(content="fim"),
        ]
    )
    orc = _orcamento()
    r = _rodar(modelo, repo, sid, orcamento=orc)
    assert r.estado == "concluida"
    passos = repo.sessao("UC1", sid)["passos"]
    assert [(p["ferramenta"], p["estado"]) for p in passos] == [
        ("resumo_canal", "ok"),
        ("metricas_video", "erro"),
    ]
    assert passos[1]["saida"]["erro"] == "argumentos_invalidos"
    assert passos[1]["saida"]["detalhes"] == "JSON inválido"
    assert passos[1]["entrada"] == {"argumentos_brutos": '{"video_id": "a"'}
    tools = [m for m in modelo.recebidas[1] if isinstance(m, ToolMessage)]
    assert [t.tool_call_id for t in tools] == ["t1", "t2"]
    assert "argumentos_invalidos" in tools[1].content
    assert orc.uso.ferramentas == 2


def test_tool_calls_invalidas_contam_no_orcamento(repo, sid):
    modelo = ModeloRoteirizado(
        respostas=[
            AIMessage(
                content="",
                invalid_tool_calls=[
                    _invalida("resumo_canal", "x", "t1"),
                    _invalida(None, "y", "t2"),
                ],
            ),
        ]
    )
    r = _rodar(modelo, repo, sid, orcamento=_orcamento(max_ferramentas=1))
    assert r.estado == "orcamento_esgotado" and r.erro_codigo == "ferramentas"
    assert len(repo.sessao("UC1", sid)["passos"]) == 1
