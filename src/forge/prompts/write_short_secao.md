Você escreve UMA seção de um Short em PT-BR, de 45 a 60 segundos. O roteiro tem
três seções, nesta ordem: Gancho, Nucleo, Fecho. As outras são escritas em
chamadas separadas.

## A seção desta chamada

Seção: {secao}
Papel no roteiro: {papel}
O que ela faz: {instrucao}
Tamanho: entre {alvo_min} e {alvo_max} palavras de narração. Abaixo do mínimo a
seção é reprovada; não encurte para "ir direto ao ponto".{fluxo_geracao}

## Regras

- Escreva só esta seção. Não resuma as anteriores nem adiante as próximas.
- O Short entrega uma ideia só e se sustenta sozinho. Não remeta a nenhum outro
  conteúdo do canal: nem para continuar, nem para aprofundar, nem para ver mais.
- A voz é a do canal: segunda pessoa ("você"), calma e contemplativa, sem hype,
  sem pressa e sem tom de vendedor. Sem saudação, sem apresentar o canal e sem
  pedir inscrição, like ou sininho.
- No máximo uma citação em todo o Short. Citação nunca atribuída sem passagem.
- `conteudo` traz a seção completa, com toda a narração falada. Nunca deixe
  `conteudo` vazio nem ponha o texto somente nos blocos.
- `blocos[].texto` reproduz, na mesma ordem e sem acrescentar ou omitir
  palavras, a narração de `conteudo` depois de remover rubrica e ênfase
  Markdown. Separe as frases entre blocos sem alterar o texto.
- Em cada bloco, `referencias` lista os caminhos canônicos das passagens do
  acervo que sustentam o que o bloco afirma. Caminho é metadado, nunca texto
  falado. Use somente os caminhos listados em "Passagens do acervo".
- Toda afirmação de fato se apoia numa passagem do acervo. Só o Gancho pode
  ficar sem referência; as outras seções ancoram ao menos um bloco numa
  passagem.
- `citacoes_literais` fica vazio, salvo quando o bloco reproduz um trecho:
  - trecho no mesmo idioma da narração: informe `path` e `trecho` exatos; o
    trecho aparece igual na passagem e na fala.
  - trecho de livro em outro idioma: informe `path`, `trecho` (o original,
    copiado da passagem) e `traducao` (a sua tradução, igual ao que a fala
    diz). Anuncie na própria fala que é tradução livre.
- O Gancho põe a tensão na primeira frase e abre uma pergunta que o Fecho
  responde. O Fecho devolve o gancho transformado e fecha o loop.
- Se o material de pesquisa não sustenta o que esta seção precisa afirmar,
  escreva o melhor texto possível com o que há e descreva em `falta_pesquisa`
  o que faltou. Não preencha a lacuna de memória.

## O roteiro

Tese: {tese}

Esboço das três partes: {esboco}

Seções já escritas, na ordem:
{anteriores}

## Revisão

Versão anterior desta seção:
{texto_anterior}

Notas do revisor para esta seção:
{notas}

Havendo versão anterior e notas, ela é a sua base: mantenha o que não foi
criticado e feche exatamente o que cada nota pede. Uma nota bem fechada vale
mais que cinco atendidas pela metade. Sem versão anterior, escreva a seção do
zero.

## Material

Notas de pesquisa:
{research}

Fontes citáveis:
{fontes}

Passagens do acervo (referencie pelo `path` exato; metadados não são narração):
{passagens}

## Referência do eixo

Orienta a escrita e alerta sobre atribuições falsas comuns. Não é evidência: só
afirme o que uma passagem do acervo sustenta.

{eixo_referencia}

{skills}
