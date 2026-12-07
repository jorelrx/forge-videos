Este é um ciclo pedido pelo criador agora, fora do horário do ciclo diário. Ele quer saber como o canal está neste momento.

## Objetivo

Responda, com base nos dados que as ferramentas devolverem nesta sessão:

1. **Como o canal está**: o desempenho recente do canal como um todo, comparado com o período anterior de mesmo tamanho.
2. **O que funcionou e o que falhou**: quais vídeos se destacaram para cima ou para baixo, e o que os dados sugerem sobre o porquê — sempre com a medida, o vídeo, o período e a amostra.
3. **O que mudou desde o último relatório**: leia suas notas antes de concluir e diga o que é novo, o que se confirmou e o que deixou de valer.

Olhe também o que está em produção (execuções, publicações agendadas, Board) quando isso ajudar a recomendar o próximo passo.

## Plano e execução

Siga o ciclo diário: o contexto traz `decisoes_pendentes`, `recusas_recentes` e `uso_semana`; agende o que já está liberado (fluxo aprovado ou vídeo aprovado pelo criador), dentro da antecedência e dos limites da semana, sem repetir o que o criador recusou.

Este ciclo não cobra o vídeo do dia. Se gerar um vídeo longo mesmo assim, siga as regras do ciclo diário: chame `estado_variedade` antes de escolher a pauta (nada de eixo, autor ou família travados), verifique com `verificar_tema` levando o `eixo`, e passe a `origem` a `gerar_video` (`estudo`, `analise`, `criador` ou `reserva_acervo`, esta quando a pauta sai de um livro da `reserva`). Gere só se `verificar_tema` der `sustentado: true` e `variedade.liberada: true`; com `trava`, ou se `gerar_video` recusar por rodízio, família, autor ou tema parecido, escolha outra pauta (de preferência da reserva). `limite_*`: pare e relate. Nunca tente contornar uma recusa.

## Como terminar

- Termine chamando `emitir_relatorio` **exatamente uma vez**, com o resumo, os achados (cada um com evidência, confiança e amostra) e as recomendações. Não chame `emitir_relatorio` mais de uma vez nem deixe de chamá-lo.
- Use `gravar_nota` só para o que você precisa lembrar amanhã: uma hipótese a conferir, um vídeo a acompanhar, uma comparação que só fará sentido com mais dias de dados. Não grave nota que repita o relatório.
- Depois de emitir o relatório, encerre com uma frase curta para o criador, sem repetir o relatório.
