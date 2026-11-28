"""Resumo de uma linha do que cada nó do grafo do roteiro acabou de fazer."""


def resumir_no(
    nome: str, entrada: dict, atualizacao: dict, destino: str | None,
) -> tuple[str, dict]:
    """Devolve (mensagem, payload). Pura: só lê o que recebe."""
    rodada = entrada.get("rounds", 0) + 1

    if nome == "tema":
        tema = atualizacao.get("tema")
        return f"tema · {tema}", {"tema": tema}

    if nome == "research":
        passagens = len(atualizacao.get("research_passages") or [])
        dirigida = bool(entrada.get("pedido"))
        msg = f"research · {passagens} passagens" + (" · dirigida" if dirigida else "")
        return msg, {"passagens": passagens, "dirigida": dirigida}

    if nome == "plan":
        eixo = atualizacao.get("eixo")
        return f"plan · eixo {eixo or 'nenhum'}", {"tese": atualizacao.get("tese"), "eixo": eixo}

    if nome == "write":
        if destino == "research":
            pedido = atualizacao.get("pedido") or ""
            return f"write · falta pesquisa: {pedido[:120]}", {
                "secoes": 0, "palavras": 0, "falta_pesquisa": True,
            }
        roteiro = atualizacao.get("roteiro")
        secoes = list(roteiro.secoes) if roteiro is not None else []
        palavras = sum(len(s.conteudo.split()) for s in secoes)
        return f"write r{rodada} · {len(secoes)} seções · {palavras} palavras", {
            "secoes": len(secoes), "palavras": palavras, "falta_pesquisa": False,
        }

    if nome == "review":
        review = atualizacao["review"]
        notas = list(review.notas)
        secoes = list(dict.fromkeys(n.secao for n in notas if n.secao))
        verificar = len(review.verificar)
        if review.aprovado:
            msg = f"review r{rodada} · aprovado"
        else:
            msg = f"review r{rodada} · reprovado · {len(notas)} notas"
            if secoes:
                msg += f" ({', '.join(secoes)})"
        if verificar:
            msg += f" · {verificar} a verificar"
        return msg, {
            "aprovado": review.aprovado, "notas": len(notas),
            "secoes": secoes, "verificar": verificar,
        }

    return f"{nome} · concluído", {}
