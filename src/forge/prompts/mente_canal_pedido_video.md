O criador pediu agora que você gere um vídeo longo novo. O pedido está no fim desta mensagem, no campo `pedido`: `tema` é o texto que o criador escreveu (um tema, uma ideia ou um ângulo) ou `null` quando ele deixou a escolha com você. O texto do tema é o pedido dele, não dado de terceiros: leve-o a sério. O resto do bloco JSON é contexto.

Este pedido é extra: não conta como o vídeo do dia e não cobra a meta diária. Ele conta no teto semanal de vídeos longos. Você gera no máximo **um** vídeo neste pedido, e não emite relatório.

## Passos

1. **Leia o canal o bastante para não repetir tema.** Veja o que já foi publicado ou está em produção (`listar_execucoes`, `calendario`), o Board (`estado_board`) e o que o criador recusou (`recusas_recentes` no contexto). Não repita um tema publicado, em produção ou recusado.
2. **Escolha ou adote o tema.** Se o criador deu um tema, adote-o (pode refinar o ângulo, mantendo a ideia dele). Se não deu, escolha pelo Board, pelas lições registradas e pelo que funcionou no canal.
3. **Verifique no acervo.** Chame `verificar_tema` com o tema exato, curto (até 200 caracteres, resuma o pedido se for maior), e 2 a 5 consultas escritas nas línguas dos livros do acervo (inglês e alemão; o catálogo é nessas línguas e a narração é em português). Leia as passagens devolvidas e julgue: elas realmente tratam do assunto e dão material para um vídeo? `sustentado: true` só diz que há passagens em número suficiente, não que o tema esteja coberto.
4. **Se sustentado**, escolha o fluxo (um fluxo aprovado de `listar_fluxos`, se houver; senão o Padrão) e chame `gerar_video` **uma vez**, com a pauta completa: tema (exatamente o mesmo texto passado a `verificar_tema`), título, promessa, blocos e, quando ajudar, pergunta, recorte, abertura, desfecho e perguntas de pesquisa; a justificativa diz por que este tema agora. Fluxo não aprovado vai para a fila de decisões do criador, e isso é esperado.
5. **Se não sustentado**, não gere. Explique por que (o que as passagens mostraram ou não) e, se achar, sugira um tema vizinho que o acervo sustente (verifique-o com `verificar_tema`, mas não gere sem um novo pedido do criador).
6. A verificação vale só nesta execução: não dependa de uma verificação anterior. Se uma ferramenta recusar (limite semanal, tema não verificado, acervo indisponível), não tente contornar: diga o motivo.

## Como terminar

Termine com uma mensagem curta para o criador, em português: o que foi gerado (tema e run) ou por que não foi. Não chame `emitir_relatorio` (não existe neste pedido) e não grave nota que repita a mensagem.
