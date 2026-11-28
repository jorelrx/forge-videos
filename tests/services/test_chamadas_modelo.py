import json
import os

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from forge.services import chamadas_modelo as cm
from forge.services.chamadas_modelo import (
    ChamadaIlegivel,
    RegistradorChamadas,
    emitir_progresso,
    instalar_registrador,
    ler_chamada,
    listar_chamadas,
    no_do_grafo,
    registrar_chamada,
)
from forge.services.redacao import Redactor


def _raw(texto="ok"):
    return AIMessage(
        content=texto,
        usage_metadata={"input_tokens": 10, "output_tokens": 2210, "total_tokens": 2220},
        response_metadata={"model_name": "m1", "provider": "claude", "finish_reason": "stop"},
    )


class _Modelo:
    model_name = "fallback"


@pytest.fixture
def eventos():
    return []


@pytest.fixture
def reg(tmp_path, eventos):
    def emit(*, kind, level, message, payload):
        eventos.append({"kind": kind, "level": level, "message": message, "payload": payload})

    return RegistradorChamadas(
        run_dir=tmp_path, etapa="roteiro", tentativa_etapa=2,
        emit=emit, redactor=Redactor([]), provider="p",
    )


def _msgs():
    return [SystemMessage("s"), HumanMessage("u")]


def test_sem_registrador_nao_grava_nem_emite(tmp_path):
    with registrar_chamada(_Modelo(), _msgs()) as c:
        c.concluir(_raw())
    assert not (tmp_path / "chamadas").exists()


def test_grava_entrada_completa(tmp_path, reg):
    with instalar_registrador(reg), no_do_grafo("write", 1):
        with registrar_chamada(
            _Modelo(), _msgs(), no="ignorado", subfase="Gancho", schema="SecaoDraft"
        ) as c:
            c.concluir(_raw())
    arq = tmp_path / "chamadas" / "001-roteiro-write.json"
    e = json.loads(arq.read_text(encoding="utf-8"))
    assert e["no"] == "write"
    assert e["rodada"] == 1
    assert e["tentativa_etapa"] == 2
    assert e["mensagens"] == [
        {"papel": "system", "conteudo": "s"},
        {"papel": "user", "conteudo": "u"},
    ]
    assert e["tokens"] == {"entrada": 10, "saida": 2210}
    assert e["modelo"] == "m1"
    assert e["schema"] == "SecaoDraft"
    assert e["desfecho"] == "ok"


def test_emite_evento_leve(reg, eventos):
    with instalar_registrador(reg), no_do_grafo("write", 1):
        with registrar_chamada(_Modelo(), _msgs(), subfase="Gancho") as c:
            c.concluir(_raw("x" * 1000))
    [ev] = eventos
    assert ev["kind"] == "llm.call"
    assert ev["payload"]["arquivo"] == "chamadas/001-roteiro-write.json"
    assert "mensagens" not in ev["payload"]
    assert len(ev["payload"]["previa"]) <= 280
    assert "write · Gancho" in ev["message"]
    assert "2.210 tokens" in ev["message"]


def test_numeracao_continua_sem_sobrescrever(tmp_path, reg):
    pasta = tmp_path / "chamadas"
    pasta.mkdir()
    antigo = pasta / "007-x-y.json"
    antigo.write_text('{"a": 1}', encoding="utf-8")
    with instalar_registrador(reg):
        with registrar_chamada(_Modelo(), _msgs(), no="n") as c:
            c.concluir(_raw())
    assert (pasta / "008-roteiro-n.json").exists()
    assert antigo.read_text(encoding="utf-8") == '{"a": 1}'


def test_erro_do_modelo_registrado_e_relancado(tmp_path, reg, eventos):
    with instalar_registrador(reg):
        with pytest.raises(TimeoutError):
            with registrar_chamada(_Modelo(), _msgs(), no="n"):
                raise TimeoutError("lento")
    e = json.loads(next((tmp_path / "chamadas").glob("*.json")).read_text(encoding="utf-8"))
    assert e["desfecho"] == "erro"
    assert e["erro"] == "TimeoutError: lento"
    assert eventos[0]["level"] == "error"


def test_estruturado_nao_serializavel_vira_texto(tmp_path, reg):
    with instalar_registrador(reg):
        with registrar_chamada(_Modelo(), _msgs(), no="n") as c:
            c.concluir(_raw(), estruturado=object())
    e = json.loads(next((tmp_path / "chamadas").glob("*.json")).read_text(encoding="utf-8"))
    assert isinstance(e["estruturado"], str)


def test_falha_de_disco_nao_derruba(reg, eventos, monkeypatch):
    def falha(*a, **k):
        raise OSError("disco")

    monkeypatch.setattr(cm.tempfile, "mkstemp", falha)
    with instalar_registrador(reg):
        with registrar_chamada(_Modelo(), _msgs(), no="n") as c:
            c.concluir(_raw())
    assert eventos == []


def test_sem_hard_link_ainda_grava(tmp_path, reg, monkeypatch):
    def falha(*a, **k):
        raise OSError("sem link")

    monkeypatch.setattr(os, "link", falha)
    with instalar_registrador(reg):
        with registrar_chamada(_Modelo(), _msgs(), no="n") as c:
            c.concluir(_raw())
    e = json.loads((tmp_path / "chamadas" / "001-roteiro-n.json").read_text(encoding="utf-8"))
    assert e["id"] == "001"


def test_previa_de_falha_traz_o_erro(reg, eventos):
    with instalar_registrador(reg):
        with pytest.raises(TimeoutError):
            with registrar_chamada(_Modelo(), _msgs(), no="n"):
                raise TimeoutError("lento")
    assert "lento" in eventos[0]["payload"]["previa"]


def test_provider_vem_do_model_provider(tmp_path, reg):
    raw = AIMessage(content="ok", response_metadata={"model_provider": "anthropic"})
    with instalar_registrador(reg):
        with registrar_chamada(_Modelo(), _msgs(), no="n") as c:
            c.concluir(raw)
    e = json.loads(next((tmp_path / "chamadas").glob("*.json")).read_text(encoding="utf-8"))
    assert e["provider"] == "anthropic"


class _ModeloOpenAI:
    model_name = "m-local"

    def __init__(self, base):
        self.openai_api_base = base


@pytest.mark.parametrize(
    ("base", "esperado"),
    [
        ("http://127.0.0.1:1234/v1", "lm-studio"),
        ("https://api.openai.com/v1", "openai"),
        (None, "openai"),
    ],
)
def test_provider_openai_compativel_local_e_lm_studio(tmp_path, reg, base, esperado):
    # O ChatOpenAI do LM Studio grava `model_provider="openai"`; o endereço
    # do servidor é o que separa um do outro.
    raw = AIMessage(content="ok", response_metadata={"model_provider": "openai"})
    with instalar_registrador(reg):
        with registrar_chamada(_ModeloOpenAI(base), _msgs(), no="n") as c:
            c.concluir(raw)
    e = json.loads(next((tmp_path / "chamadas").glob("*.json")).read_text(encoding="utf-8"))
    assert e["provider"] == esperado


def test_provider_lm_studio_tambem_em_falha_sem_resposta(tmp_path, reg):
    with instalar_registrador(reg):
        with pytest.raises(TimeoutError):
            with registrar_chamada(_ModeloOpenAI("http://127.0.0.1:1234/v1"), _msgs(), no="n"):
                raise TimeoutError("lento")
    e = json.loads(next((tmp_path / "chamadas").glob("*.json")).read_text(encoding="utf-8"))
    assert e["provider"] == "lm-studio"


def test_ler_chamada_recusa_id_com_quebra_de_linha(tmp_path):
    with pytest.raises(ValueError):
        cm.ler_chamada(tmp_path, "001" + chr(10))


def test_redactor_limpa_segredo(tmp_path, reg):
    r = RegistradorChamadas(
        run_dir=tmp_path, etapa="roteiro", tentativa_etapa=1,
        emit=None, redactor=Redactor(["sk-segredo"]), provider=None,
    )
    with instalar_registrador(r):
        with registrar_chamada(_Modelo(), [HumanMessage("chave sk-segredo")], no="n") as c:
            c.concluir(_raw())
    texto = next((tmp_path / "chamadas").glob("*.json")).read_text(encoding="utf-8")
    assert "[REDACTED]" in texto
    assert "sk-segredo" not in texto


def test_emitir_progresso(reg, eventos):
    emitir_progresso("antes")
    assert eventos == []
    with instalar_registrador(reg):
        emitir_progresso("Gancho 1/9", secao="Gancho")
    [ev] = eventos
    assert ev["kind"] == "stage.progress"
    assert ev["payload"] == {"secao": "Gancho"}
    assert ev["message"] == "Gancho 1/9"


def test_listar_e_ler(tmp_path, reg):
    with instalar_registrador(reg):
        for n in ("a", "b"):
            with registrar_chamada(_Modelo(), _msgs(), no=n) as c:
                c.concluir(_raw())
    itens = listar_chamadas(tmp_path)
    assert [i["id"] for i in itens] == ["001", "002"]
    assert "mensagens" not in itens[0]
    assert itens[0]["tamanhos"]["resposta"] > 0
    assert ler_chamada(tmp_path, "002")["id"] == "002"
    with pytest.raises(ValueError):
        ler_chamada(tmp_path, "../x")
    with pytest.raises(FileNotFoundError):
        ler_chamada(tmp_path, "099")
    (tmp_path / "chamadas" / "003-x-y.json").write_text("{", encoding="utf-8")
    with pytest.raises(ChamadaIlegivel):
        ler_chamada(tmp_path, "003")
    assert len(listar_chamadas(tmp_path)) == 2
    assert listar_chamadas(tmp_path / "nada") == []


def test_modulo_exporta_registrador_atual(reg):
    assert cm.registrador_atual() is None
    with instalar_registrador(reg):
        assert cm.registrador_atual() is reg
