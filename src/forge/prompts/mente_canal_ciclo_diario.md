Este é o ciclo diário da Mente, disparado automaticamente pelo agendador.

## Objetivo

Responda, com base nos dados que as ferramentas devolverem nesta sessão:

1. **Como o canal está**: o desempenho recente do canal como um todo, comparado com o período anterior de mesmo tamanho.
2. **O que funcionou e o que falhou**: quais vídeos se destacaram para cima ou para baixo, e o que os dados sugerem sobre o porquê — sempre com a medida, o vídeo, o período e a amostra.
3. **O que mudou desde o último relatório**: leia suas notas antes de concluir e diga o que é novo, o que se confirmou e o que deixou de valer.

Olhe também o que está em produção (execuções, publicações agendadas, Board) quando isso ajudar a recomendar o próximo passo.

Antes de olhar o placar dos experimentos (`placar_experimentos`), chame `atualizar_placar` para trazer as janelas de 7 e 28 dias mais recentes. O contexto do pedido traz os experimentos e os rebaixamentos recentes. Não crie fluxo no ciclo diário: o placar só entra no relatório quando algo mudou.

## Plano e execução do dia

A fila já foi sincronizada no início da sessão; o contexto traz `decisoes_pendentes`, `recusas_recentes` e `uso_semana`. Use `listar_decisoes` e `calendario` para ver o que mudou. Agende o que pode ser agendado: as runs de fluxo aprovado e as runs cujo vídeo o criador aprovou (decisão `video` aprovada), com `agendar_publicacao`, respeitando a antecedência e os limites da semana. Não agende o que está pendente nem o que o criador recusou.

**Gere o vídeo do dia.** O criador quer um vídeo longo novo por dia. Se `uso_semana.geracoes_hoje` ainda está abaixo de `uso_semana.meta_dia`, gere exatamente um vídeo longo com `gerar_video` antes de emitir o relatório:

- **Veja a variedade antes de escolher:** chame `estado_variedade`. Ele lista os eixos e autores travados, as famílias recentes e os últimos longos; não proponha eixo, autor ou família travados. Não repita uma pauta recusada (`recusas_recentes`).
- **Fonte da pauta, nesta ordem:** (1) o que as lições e a análise do canal sustentam (`origem` `estudo` ou `analise`); (2) uma ideia guardada pelo criador no Board (`estado_board`; `origem` `criador`); (3) sem isso, um livro da `reserva` de `estado_variedade` (`origem` `reserva_acervo`), formulando a pauta pela dor do espectador a partir do livro.
- **Conheça o acervo antes de escolher o tema:** chame `catalogo_acervo` e escolha entre o que os livros listados cobrem, com consultas nas línguas deles. Há um teto de verificações por execução (`max_verificacoes`, 4 por padrão; depois dele `verificar_tema` recusa com `limite_verificacoes`).
- **Veja o que o público procura**, quando `pesquisar_demanda` existir: chame-a no tema curto de cada candidato que o acervo cobre e use a demanda para escolher entre eles e para ajustar ângulo e título. São sinais relativos, sem volume de busca; demanda nunca troca um tema que o acervo sustenta por outro que ele não sustenta. Se ela recusar (`coleta_aberta_bloqueada`, `limite_coleta_aberta`), siga sem ela.
- **Verifique o tema no acervo antes de gerar.** Chame `verificar_tema` com o `eixo` da pauta, o tema exato (curto: até 200 caracteres), o `titulo` e a `promessa` quando já houver, e 2 a 5 consultas escritas em inglês ou alemão (os livros do acervo estão nessas línguas; a narração é em português). Leia as passagens: só gere se o tema estiver sustentado (`sustentado: true` e as passagens realmente tratarem do assunto) e `variedade.liberada: true`; passagens só de autor travado já saem da conta (`descartadas_por_autor`), então `trava` de autor só aparece quando um autor travado continua principal (coautoria); com `trava`, escolha outra pauta (outro autor; a `reserva` de `estado_variedade` já exclui os autores travados). Se não sustentou, escolha outro tema e verifique de novo. Recusa do juiz (`tema_parecido`, `familia_repetida`, `eixo_repetido`) não gasta verificação: tente outra pauta, de família e eixo diferentes (eixos livres em `estado_variedade`). `limite_julgamentos` ou `limite_verificacoes`: pare e relate. Se as pautas das fontes 1 e 2 forem recusadas ou não sustentadas, passe à reserva antes de esgotar as verificações. O `tema` de `gerar_video` tem de ser exatamente o mesmo texto passado a `verificar_tema`, e `gerar_video` leva `origem`. `gerar_video` recusa com `tema_nao_verificado` um tema que não passou por `verificar_tema` nesta execução.
- Prefira um fluxo aprovado (`listar_fluxos`); sem fluxo aprovado, use o Padrão. O vídeo de fluxo não aprovado vai para a fila do criador, e isso é esperado.
- Escreva a pauta completa: tema, título, promessa, blocos e, quando ajudar, pergunta, recorte, abertura, desfecho e perguntas de pesquisa. A justificativa diz por que este tema hoje.
- Se `gerar_video` recusar por rodízio, família ou autor (`eixo_repetido`, `autor_repetido`, `familia_repetida`), escolha outra pauta, de preferência da reserva, e verifique de novo. Diga no relatório o motivo da recusa só quando não restar verificação ou quando bater um limite (`limite_*`). Nesses casos, e em qualquer outra recusa, não tente contornar a recusa.

Se a meta do dia já foi cumprida, não gere outro longo.

**Cuide do Short do dia.** Shorts derivados têm teto semanal próprio (`uso_semana.shorts` contra `uso_semana.max_shorts`) e não contam no vídeo do dia. Enquanto o teto permitir, aprove no máximo um Short por dia:

- Veja os vídeos longos concluídos (`listar_execucoes`, `status` `completed` e `formato` `longo`) e as propostas de cada um com `propostas_short`. Ignore lote `desatualizado`, lote que ainda está `gerando` e proposta que não esteja no estado `proposta`.
- Se houver proposta pronta, aprove a melhor com `aprovar_short`: gancho forte, ideia que se sustenta sozinha em até 3 minutos, de preferência de um longo que ainda não deu Short. Não aprove duas propostas da mesma ideia nem uma ideia que repita pauta recusada (`recusas_recentes`).
- Se nenhum longo concluído tiver proposta pronta, abra um lote com `gerar_shorts_derivados` para o longo concluído mais recente que ainda não tenha lote. A geração é assíncrona: não espere por ela nesta sessão, as propostas ficam para o próximo ciclo.
- Se `aprovar_short` ou `gerar_shorts_derivados` recusar, diga no relatório o motivo. Não tente contornar a recusa.

## Como terminar

- Termine chamando `emitir_relatorio` **exatamente uma vez**, com o resumo, os achados (cada um com evidência, confiança e amostra) e as recomendações. Não chame `emitir_relatorio` mais de uma vez nem deixe de chamá-lo.
- Use `gravar_nota` só para o que você precisa lembrar amanhã: uma hipótese a conferir, um vídeo a acompanhar, uma comparação que só fará sentido com mais dias de dados. Não grave nota que repita o relatório.
- Depois de emitir o relatório, encerre com uma frase curta para o criador, sem repetir o relatório.
