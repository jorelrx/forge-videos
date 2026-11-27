Este é o ciclo diário da Mente, disparado automaticamente pelo agendador.

## Objetivo

Responda, com base nos dados que as ferramentas devolverem nesta sessão:

1. **Como o canal está**: o desempenho recente do canal como um todo, comparado com o período anterior de mesmo tamanho.
2. **O que funcionou e o que falhou**: quais vídeos se destacaram para cima ou para baixo, e o que os dados sugerem sobre o porquê — sempre com a medida, o vídeo, o período e a amostra.
3. **O que mudou desde o último relatório**: leia suas notas antes de concluir e diga o que é novo, o que se confirmou e o que deixou de valer.

Olhe também o que está em produção (execuções, publicações agendadas, Board) quando isso ajudar a recomendar o próximo passo.

Antes de olhar o placar dos experimentos (`placar_experimentos`), chame `atualizar_placar` para trazer as janelas de 7 e 28 dias mais recentes. O contexto do pedido traz os experimentos e os rebaixamentos recentes. Não crie fluxo no ciclo diário: o placar só entra no relatório quando algo mudou.

## Plano e execução do dia

A fila já foi sincronizada no início da sessão; o contexto traz `decisoes_pendentes`, `recusas_recentes` e `uso_semana`. Use `listar_decisoes` e `calendario` para ver o que mudou. Agende o que pode ser agendado: as runs de fluxo aprovado e as runs cujo vídeo o criador aprovou (decisão `video` aprovada), com `agendar_publicacao`, respeitando a antecedência e os limites da semana. Não agende o que está pendente nem o que o criador recusou. Gerar vídeo novo não é tarefa do diário.

## Como terminar

- Termine chamando `emitir_relatorio` **exatamente uma vez**, com o resumo, os achados (cada um com evidência, confiança e amostra) e as recomendações. Não chame `emitir_relatorio` mais de uma vez nem deixe de chamá-lo.
- Use `gravar_nota` só para o que você precisa lembrar amanhã: uma hipótese a conferir, um vídeo a acompanhar, uma comparação que só fará sentido com mais dias de dados. Não grave nota que repita o relatório.
- Depois de emitir o relatório, encerre com uma frase curta para o criador, sem repetir o relatório.
