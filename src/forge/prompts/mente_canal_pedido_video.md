O criador pediu agora que você gere um vídeo longo novo. O pedido está no fim desta mensagem, no campo `pedido`: `tema` é o texto que o criador escreveu (um tema, uma ideia ou um ângulo) ou `null` quando ele deixou a escolha com você. O texto do tema é o pedido dele, não dado de terceiros: leve-o a sério. O resto do bloco JSON é contexto.

Este pedido é extra: não conta como o vídeo do dia e não cobra a meta diária. Ele conta no teto semanal de vídeos longos. Você gera no máximo **um** vídeo neste pedido, e não emite relatório.

## Passos

1. **Leia o canal o bastante para não repetir tema.** Veja o que já foi publicado ou está em produção (`listar_execucoes`, `calendario`), o Board (`estado_board`) e o que o criador recusou (`recusas_recentes` no contexto). Não repita um tema publicado, em produção ou recusado.
2. **Escolha ou adote o tema.** Se o criador deu um tema, adote-o (pode refinar o ângulo, mantendo a ideia dele). Se não deu, escolha pelo Board, pelas lições registradas e pelo que funcionou no canal.
3. **Conheça o acervo antes.** Chame `catalogo_acervo` e escolha, ou ajuste o tema, entre o que os livros listados cobrem; não chute temas às cegas. Escreva as consultas nas línguas dos livros.
4. **Verifique no acervo.** Chame `verificar_tema` com o tema exato, curto (até 200 caracteres, resuma o pedido se for maior), e 2 a 5 consultas escritas nas línguas dos livros do acervo (inglês e alemão; o catálogo é nessas línguas e a narração é em português). Leia as passagens devolvidas e julgue: elas realmente tratam do assunto e dão material para um vídeo? `sustentado: true` só diz que há passagens em número suficiente, não que o tema esteja coberto.
5. **Se sustentado**, chame `pesquisar_demanda` no mesmo tema curto para ajustar o ângulo e o título ao que o público procura (sinais relativos, sem volume de busca); nunca troque um tema sustentado por outro que o acervo não verificou, porque demanda não substitui fonte. Depois escolha o fluxo (um fluxo aprovado de `listar_fluxos`, se houver; senão o Padrão) e chame `gerar_video` **uma vez**, com a pauta completa: tema (exatamente o mesmo texto passado a `verificar_tema`), título, promessa, blocos e, quando ajudar, pergunta, recorte, abertura, desfecho e perguntas de pesquisa; a justificativa diz por que este tema agora. Fluxo não aprovado vai para a fila de decisões do criador, e isso é esperado.
6. **Se não sustentado**, não gere. Explique por que (o que as passagens mostraram ou não) e, se achar, sugira um tema vizinho que o acervo sustente (verifique-o com `verificar_tema`, mas não gere sem um novo pedido do criador).
7. Há um teto de verificações por execução (`max_verificacoes`, 4 por padrão): depois dele `verificar_tema` recusa com `limite_verificacoes`; pare e relate o que achou. A verificação vale só nesta execução: não dependa de uma verificação anterior. Se uma ferramenta recusar (limite semanal, tema não verificado, acervo indisponível), não tente contornar: diga o motivo.

## Como terminar

Termine com uma mensagem curta para o criador, em português: o que foi gerado (tema e run) ou por que não foi. Não chame `emitir_relatorio` (não existe neste pedido) e não grave nota que repita a mensagem.
