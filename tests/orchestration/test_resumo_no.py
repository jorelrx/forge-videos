from forge.domain.models import Nota, ReviewResult
from forge.orchestration.resumo_no import resumir_no


def _nota(secao):
    return Nota(dimensao="d", problema="p", sugestao="s", secao=secao)


def test_resumo_review_reprovado():
    review = ReviewResult(
        aprovado=False,
        notas=[_nota("Gancho"), _nota("Espelho"), _nota("Gancho")],
        verificar=["x"],
    )
    msg, payload = resumir_no("review", {"rounds": 1}, {"review": review}, None)
    assert msg == "review r2 · reprovado · 3 notas (Gancho, Espelho) · 1 a verificar"
    assert payload["aprovado"] is False
    assert payload["notas"] == 3


def test_resumo_review_aprovado():
    msg, _ = resumir_no("review", {"rounds": 0}, {"review": ReviewResult(aprovado=True)}, None)
    assert msg == "review r1 · aprovado"


def test_resumo_write_handoff():
    msg, _ = resumir_no("write", {}, {"pedido": "falta dado"}, "research")
    assert msg == "write · falta pesquisa: falta dado"


def test_resumo_research_dirigida():
    msg, payload = resumir_no(
        "research", {"pedido": "p"}, {"research_passages": [1, 2, 3]}, None,
    )
    assert msg == "research · 3 passagens · dirigida"
    assert payload == {"passagens": 3, "dirigida": True}


def test_resumo_desconhecido():
    assert resumir_no("outro", {}, {}, None) == ("outro · concluído", {})
