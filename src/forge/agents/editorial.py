from langchain_core.messages import HumanMessage

from forge.agents.research import ResearchBundle
from forge.domain.editorial import PropostasEditoriais
from forge.domain.fluxo_geracao import instrucoes_do_fluxo
from forge.domain.formato import PERFIL_LONGO, PerfilFormato
from forge.llms.model import invoke_structured

_PEDIDO_LONGO = (
    "Proponha dois ou três recortes distintos para um ensaio filosófico em português "
    "do Brasil. Em cada proposta, escreva um título de trabalho, uma situação observável "
    "para abrir, uma pergunta específica, a virada filosófica, como retomar a abertura "
    "no fecho e uma direção visual concreta para a thumbnail. "
)

# Formato com outra arquitetura pede o recorte no vocabulário dele. O campo
# `thumbnail` da proposta continua obrigatório; no Short ele guarda a direção
# visual da primeira imagem, porque o Short não tem thumbnail.
_PEDIDO_POR_FORMATO = {
    "short": (
        "Proponha dois ou três recortes distintos para um Short vertical em português "
        "do Brasil, com uma ideia só, em três partes: Gancho, Nucleo e Fecho. Em cada "
        "proposta, escreva um título de trabalho, uma situação observável para o Gancho, "
        "uma pergunta específica, a virada filosófica que o Nucleo entrega, como o Fecho "
        "retoma o Gancho e, no campo thumbnail, uma direção visual concreta para a primeira "
        "imagem do Short. "
    ),
}


def propor_recortes(
    model, tema: str, tese: str | None, bundle: ResearchBundle, *,
    fluxo=None, referencias_editoriais: str = "", run_dir=None,
    perfil: PerfilFormato = PERFIL_LONGO,
) -> PropostasEditoriais:
    evidencias = "\n".join(
        f"{p.path} | {p.title} | {p.text[:450]}"
        for p in bundle.passages if p.path
    )
    prompt = (
        _PEDIDO_POR_FORMATO.get(perfil.formato, _PEDIDO_LONGO)
        + "Em fonte, use exclusivamente "
        "um caminho do acervo listado abaixo. Apresente um ângulo que as passagens sustentem. "
        "Mantenha a tese fornecida quando houver.\n\n"
        f"Tema: {tema}\nTese fornecida: {tese or '(livre)'}\n"
        f"Fluxo: {instrucoes_do_fluxo(fluxo, perfil) or 'padrão'}\n\n"
        f"Pesquisa: {bundle.brief}\n\nPassagens:\n{evidencias}\n\n"
        "Use as referências editoriais fornecidas apenas para entender temas e formatos. "
        "Crie recortes originais e sustente as atribuições apenas no acervo.\n"
        f"Referências editoriais: {referencias_editoriais or '(nenhuma)'}"
    )
    recortes = invoke_structured(
        model, PropostasEditoriais, [HumanMessage(content=prompt)],
        run_dir=run_dir, etapa="pesquisa", subfase="recortes-editoriais",
    )
    caminhos = {p.path for p in bundle.passages if p.path}
    if any(p.fonte not in caminhos for p in recortes.propostas):
        raise ValueError("A proposta editorial citou uma passagem fora da pesquisa")
    return recortes
