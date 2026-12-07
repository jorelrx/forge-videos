# Mente em agentes, com vídeos longos variados — design

Data: 2026-12-07. Estado: aprovada pelo criador em 2026-12-07; plano ainda não escrito.
Revisão por leitor independente feita; as decisões marcadas "decisão minha" são
do autor da spec, não do criador.

## Intenção

Hoje a Mente do canal faz tudo numa sessão só. O ciclo diário analisa o canal,
atualiza o placar, agenda, escolhe e verifica o tema, gera o vídeo do dia, cuida
do Short e escreve o relatório. No domingo o ciclo semanal soma a isso os
estudos, as lições, os experimentos e o plano da semana. Três efeitos medidos
(ver [docs/acompanhamento/mente-canal.md](../../acompanhamento/mente-canal.md)):

- Cada ciclo gasta de 400 a 670 mil tokens e esbarra no teto.
- Os estudos nunca andaram: 0 análises e 0 lições desde 27/11.
- Os vídeos longos saem quase iguais. Dos nove longos da Mente, dois temas
  foram repetidos literalmente, todos são "pequeno dilema social em forma de
  pergunta", e cinco dos últimos sete são do eixo `estoicismo` com a mesma dupla
  de autores (Epicteto e Marco Aurélio), num acervo de 78 livros.

O criador quer duas coisas:

1. **Desacoplar** as análises e tarefas da Mente em agentes, cada um focado na
   própria meta e área, em vez de um ciclo que faz tudo.
2. **Vídeos longos variados**, indicados a partir dos estudos e análises que a
   Mente faz, para o canal trazer sempre conteúdo novo.

## Decisões do criador

- **Agentes independentes com quadro compartilhado.** Cada agente roda sozinho e
  só se comunica pelo que grava no banco. Não há agente coordenador: quem roda e
  quando é regra de código.
- **Fila.** Continua valendo uma sessão em andamento por canal. Quem chega com
  outra rodando espera a vez.
- **A conversa com o criador também entra na fila.**
- **A indicação de vídeo longo novo vem dos estudos e análises.**
- **Variedade só nos longos.** Short derivado pode repetir o tema base do longo
  de origem.
- **Variedade por rodízio em código (eixo e autor) mais juiz de novidade.**
- **O juiz barra o mesmo assunto e também a mesma família de assunto.** Família é
  o tipo de situação de que o vídeo trata (relações e comunicação do dia a dia,
  morte, trabalho, liberdade...). Assunto já feito é barrado contra todo o
  histórico; família é barrada quando já apareceu nos últimos longos.
- **Sem indicação válida no dia, vale a reserva pelo acervo**: candidatas
  montadas a partir de livros e autores que ainda não sustentaram um vídeo.
- **Pedido de vídeo com tema do criador segue as mesmas regras** de rodízio e
  novidade, e pode ser recusado.
- **Agenda de publicação por regra de código, sem modelo, nascendo desligada.**
- **Ordem de entrega**: 1. Variedade, 2. Agentes e fila, 3. Quadro de
  indicações, 4. Agenda por código.

## Objetivos

- Nenhum vídeo longo da Mente repete eixo ou autor além do rodízio, nem é
  variação de um tema que o canal já fez.
- Cada agente tem meta, ferramentas, contexto, horário, orçamento e regra de
  término próprios. A falha de um não impede os outros de rodar.
- Os estudos passam a acontecer todo dia, em fatias pequenas, e alimentam as
  pautas.
- O vídeo do dia continua obrigatório (um longo por dia).
- Vídeo liberado para publicar não fica parado esperando um ciclo.

## Não-objetivos

- Agente coordenador que decide quem roda.
- Agentes em paralelo no mesmo canal.
- Modelo diferente por agente: todos usam o modelo da Mente escolhido em
  Serviços › Modelos, e cada sessão fica presa ao modelo do preparo, como hoje.
- Mudar o pipeline de roteiro ou os gates do roteiro. Na pesquisa há uma única
  mudança: as passagens verificadas da pauta entram como ponto de partida (ver
  "Fontes da pauta na run").
- Variedade nos Shorts.
- Escolha inteligente de título ou de horário de publicação.
- Mexer em runs do criador: nenhuma regra nova toca run sem a marca da Mente.

## Anti-objetivos (falha mesmo que "funcione")

- Um longo sair repetido porque os estudos falharam ou o quadro estava vazio.
- A regra de variedade depender só de instrução no prompt. O prompt de hoje já
  diz "não repita" e a repetição aconteceu.
- A Agenda publicar algo que as travas de hoje recusariam, tornar um vídeo
  público na hora, ou agendar run do criador.
- A Agenda nascer ligada, ou ligar junto com a ativação da Mente.
- A fila travar o canal: sessão presa na fila para sempre, ou conversa do
  criador esperando sem a tela dizer por quê.
- O trabalho de um agente ficar invisível: toda rodada aparece no Histórico com
  o agente, o desfecho e o motivo.

## Abordagens consideradas

**Como os agentes se coordenam**

- **A. Independentes, quadro compartilhado** (escolhida). Cada agente roda no
  próprio horário e lê e grava no banco. Isolamento real, sem ponto único de
  falha. Custo: ninguém olha o todo numa chamada só.
- **B. Coordenador.** Um agente lê o estado e dispara os outros. Visão unida,
  mas é mais uma chamada de modelo e, se falha, o dia para. Rejeitada.

**Concorrência**

- **Fila** (escolhida). Uma sessão por vez; um `claude -p` por vez, o que poupa
  a cota da assinatura. Custo: quem chega espera.
- **Paralelo por agente.** Isolamento maior e conversa sem espera, mas vários
  processos disputando cota e teto diário. Rejeitada.

**Como garantir variedade**

- **Rodízio por código.** Determinístico, sem token, mas cego a temas parecidos
  com autores diferentes.
- **Juiz de novidade.** Pega o "quase o mesmo nome", mas custa uma chamada e é
  subjetivo.
- **Os dois** (escolhida). O rodízio é a trava dura na geração; o juiz filtra
  antes.

**Rigor do juiz de novidade**

- Só o mesmo assunto. Sobra mais pauta, mas a sensação de "tudo parecido"
  continua: os nove longos são de uma família só.
- **Assunto e família** (escolhida). Variedade visível de um dia para o outro.
  Custo: juiz mais rígido e reserva pelo acervo usada com mais frequência.

**Dia sem indicação válida**

- Variedade vence e o dia fica sem vídeo. Rejeitada: o vídeo do dia é
  obrigatório.
- Vídeo do dia vence e o rodízio é ignorado. Rejeitada: a repetição voltaria
  quando os estudos falhassem.
- **Reserva pelo acervo** (escolhida).

**Agenda de publicação**

- Agente com modelo escolhendo título e horário. Rejeitada: o julgamento agrega
  pouco e é a parte em que errar custa caro.
- **Regra de código** (escolhida).

## Estado atual que o desenho usa

- O banco está na v21. As migrações novas começam na v22.
- `verificar_tema` ([services/mente_canal_plano.py](../../../src/forge/services/mente_canal_plano.py))
  devolve, por passagem aprovada, `livro` e `autores`. A verificação vive na
  instância de `PlanoMente`, ou seja, vale só dentro da mesma execução.
- O eixo de um vídeo só nasce dentro da run, no nó `plan`
  ([agents/plan.py](../../../src/forge/agents/plan.py)), e fica no frontmatter de
  `02-plan*.md`. Os autores citados ficam em `video/citacoes.json`.
- Os eixos são quatro (`EIXOS` em [skills/loader.py](../../../src/forge/skills/loader.py)):
  `estoicismo`, `autoconhecimento`, `niilismo-absurdo`, `etica-digital-ia`. O
  `plan` também pode classificar sem eixo.
- `pedido_video` já é um agente estreito: tipo de sessão, prompt próprio, lista
  restrita de ferramentas (`PEDIDO_VIDEO`) e regra de término própria. Os agentes
  novos seguem esse molde.
- O agendador ([services/agenda_mente_canal.py](../../../src/forge/services/agenda_mente_canal.py))
  dispara uma sessão por dia e marca `ultimo_ciclo_diario` antes de preparar.

---

## Fase 1: Variedade dos longos

Entra dentro do ciclo de hoje, antes de existirem agentes. Vale para toda
geração de vídeo longo pela Mente: ciclo diário, ciclo semanal, ciclo manual,
pedido de vídeo e conversa.

### Histórico de pautas

O código mantém, por canal, o histórico dos vídeos longos com o que a regra
precisa: tema, título, eixo, família de assunto, autores com contagem, autor
principal, run e data.

- **Entram**: todo longo do canal que não falhou de vez. Isso inclui os longos do
  criador de antes da Mente, os que estão em produção e os concluídos, publicados
  ou não.
- **Não entram**: Shorts e run cancelada.
- **Run que falhou segura o tema por 7 dias** (decisão minha, configurável). Uma
  run `failed` pode ser retomada e concluir dias depois (aconteceu com
  `45d065f5`). Enquanto ela tiver menos de 7 dias desde a falha, continua no
  histórico para o juiz de novidade (o tema não pode ser proposto de novo), mas
  não conta no rodízio. Passado o prazo, o tema pode voltar, só por uma pauta
  nova que passe por todas as regras; não há retentativa automática. Se o
  criador retomar uma run falha antiga cujo tema já foi refeito, a retomada não
  é barrada: é ação do criador.
- **De onde vêm eixo e autores**: enquanto a run está em produção, vale o que a
  geração declarou (abaixo). Depois de concluída, vale o que a run produziu de
  fato: eixo do plano e autores de `video/citacoes.json`. Para os longos antigos,
  um preenchimento único lê esses dois artefatos; run sem eles entra só com tema
  e título (conta para o juiz, não para o rodízio).
- **Autor principal**: o autor com mais passagens. Na geração, conta as passagens
  aprovadas em `verificar_tema`; na run concluída, as entradas de
  `citacoes.json`. No empate, todos os empatados são autores principais.
- Vídeo sem eixo conta como um valor próprio (`sem_eixo`) no rodízio, para que
  "sem eixo" não vire um caminho de fuga.

Onde isso fica gravado (tabela nova ou leitura na hora com cache) é do
construtor. O que é fixo: a regra lê do banco e das pastas das execuções, nunca
do YouTube, e a conferência roda dentro da transação que cria a run, como os
limites de hoje.

### Rodízio (trava em código)

A geração de vídeo longo recusa (em `verificar_tema`, assim que a regra pode
ser conferida, e de novo em `gerar_video`, que passa a receber o **eixo**):

- `eixo_repetido`: o eixo é o mesmo dos últimos `N` longos do histórico.
  Padrão `N = 2` (`FORGE_MENTE_CANAL_MAX_EIXO_SEGUIDOS`): no máximo dois longos
  seguidos do mesmo eixo.
- `autor_repetido`: um autor principal da pauta já foi autor principal em `M` dos
  últimos `J` longos. Padrão `M = 2`, `J = 7`
  (`FORGE_MENTE_CANAL_MAX_AUTOR_NA_JANELA`, `FORGE_MENTE_CANAL_JANELA_AUTOR`).

A recusa diz qual eixo ou autor travou e quais estão livres. Os autores da pauta
vêm da verificação do tema naquela execução, nunca do que o modelo declara.

**Quem diz o eixo** (decisão minha). O modelo que propõe a pauta não é quem a
classifica: senão bastaria rotular diferente para passar na trava. A chamada do
juiz de novidade (abaixo) também classifica o eixo da pauta, com o mesmo resumo
de eixos que o `plan` usa, e é esse eixo que vale para o rodízio. O eixo que a
Mente declara em `gerar_video` serve só de reserva quando o juiz falha. O valor
é um dos quatro de `EIXOS` ou `sem_eixo`.

**Eixo fixado na run.** O eixo que valeu na trava segue no snapshot da run e o nó
`plan` o usa em vez de classificar de novo. Sem isso a trava e o roteiro
poderiam discordar.

**Fontes da pauta na run** (decisão minha). A trava de autor conta as passagens
que `verificar_tema` aprovou, mas a run pesquisa de novo com as próprias
consultas e pode acabar citando outro autor (`45d065f5` terminou com Epicteto em
51 de 53 citações). Para a trava valer no vídeo, as passagens verificadas seguem
no snapshot e a pesquisa da run as recebe na frente, como ponto de partida; as
buscas da run continuam como hoje e somam a elas. Depois de concluída, o
histórico usa as citações reais: se o vídeo ainda assim derivar para outro
autor, o rodízio dos dias seguintes enxerga o autor verdadeiro.

### Juiz de novidade

Uma chamada de modelo compara a pauta candidata com os temas e títulos do
histórico e responde três coisas: o eixo da pauta, a família de assunto dela e
se ela é nova. A pauta julgada é o tema e, quando a Mente já os tiver, o título
e a promessa (`verificar_tema` passa a aceitá-los como opcionais). O tema de
`gerar_video` continua tendo de ser o mesmo texto verificado.

- **Mesmo assunto**: a pauta é variação de algo que o canal já fez, em qualquer
  ponto do histórico ("voltar atrás num convite" depois de "voltar atrás depois
  de aceitar um convite"). Recusa `tema_parecido`, com o vídeo parecido e o
  motivo.
- **Mesma família**: a pauta trata do mesmo tipo de situação que algum dos
  últimos `F` longos, mesmo com assunto diferente ("recusar um convite" depois de
  "responder a mensagem do trabalho": as duas são relações e comunicação do dia
  a dia). Padrão `F = 5` (`FORGE_MENTE_CANAL_JANELA_FAMILIA`). Recusa
  `familia_repetida`, com o vídeo da mesma família e o motivo.
- A família é um rótulo curto que o juiz dá, sem lista fechada, mas **os rótulos
  têm de ser comparáveis**: o juiz recebe os rótulos que o canal já usa e reusa
  um deles sempre que servir; só cria rótulo novo quando nenhum serve. O rótulo
  fica gravado no histórico de cada longo.
- Os longos antigos ganham o rótulo num preenchimento único (uma chamada para a
  lista inteira), que roda antes de a primeira leitura da variedade ou o
  primeiro veredicto ser devolvido. Não é preenchido aos poucos: a janela dos
  últimos `F` precisa estar rotulada desde o primeiro dia.
- O que o juiz vê: os últimos `F` longos marcados como recentes, com a família de
  cada um, e o resto do histórico só com tema e título.
- **Roda antes da busca no acervo.** O juiz é o primeiro passo de
  `verificar_tema`: assunto, família e eixo são julgados (e o rodízio de eixo
  conferido) antes de qualquer consulta. Pauta barrada aí é recusada na hora
  (`tema_parecido`, `familia_repetida`, `eixo_repetido`) e **não gasta uma das
  verificações da execução** (`max_verificacoes`). Sem isso, no primeiro dia,
  com os cinco longos recentes numa família só, o Produtor queimaria as quatro
  verificações em pautas que o juiz recusaria depois. As chamadas do juiz têm
  teto próprio por execução (o construtor define, na casa de 8).
- Só a trava de autor precisa das passagens: ela é conferida no fim de
  `verificar_tema`, e a saída já diz se a pauta está liberada ou qual regra
  travou. Verificação sustentada mas travada pelo autor conta no teto de
  verificações; a leitura da variedade lista os autores travados para a Mente
  evitar esse caso.
- `gerar_video` usa o veredicto que `verificar_tema` guardou para aquele tema na
  mesma execução (não chama o juiz de novo) e reconfere, dentro da transação que
  cria a run, só o que é barato: rodízio de eixo e de autor, família contra a
  janela, limites e, na Fase 3, o estado da indicação. Chamada de modelo nunca
  roda dentro da transação.
- A lista comparada cabe em uma chamada: tema e título de cada longo, do mais
  novo ao mais antigo, com corte por tamanho (o construtor define o teto).
- **Juiz que falha não bloqueia** (decisão minha): uma nova tentativa e, se
  falhar de novo, a geração segue, a run fica marcada como "novidade não
  julgada" e isso aparece em "Por que este vídeo". O rodízio continua valendo
  por código, com o eixo declarado pela Mente. Nesse caso as regras de assunto
  e de família não são aplicadas àquela pauta. Motivo: um soluço do modelo não
  deve custar o vídeo do dia.
- Entra pelo mesmo caminho dos executores da Mente que o juiz de relevância já
  usa (`ExecutoresMente`), para os testes o substituírem. Qual modelo responde
  (o da Mente ou o da Produção) é do construtor.

### Reserva pelo acervo

Uma leitura nova para a Mente (sem cota, presente em toda sessão que pode gerar
vídeo) devolve o estado da variedade e as candidatas da reserva:

- eixos travados e livres agora, autores travados agora, e as famílias de
  assunto dos últimos longos (as que o juiz vai barrar);
- livros do acervo ordenados por "nunca sustentou um longo" e, depois, "há mais
  tempo sem sustentar", com título, autores, idiomas e assuntos, excluindo os de
  autor travado. Lista curta (o construtor define o tamanho, na casa de 8).

O código não escreve tema: ele entrega os livros. O modelo formula a pauta pela
dor do espectador a partir de um desses livros, verifica no acervo e gera. A
pauta da reserva passa pelo rodízio e pelo juiz como qualquer outra.

Na Fase 1 ainda não há quadro de indicações, então o prompt dos ciclos passa a
mandar: ler o estado da variedade antes de escolher o tema; preferir o que as
lições e a análise do canal sustentam; e, sem isso, partir da reserva. A run
guarda a origem da pauta (`estudo`, `analise`, `reserva_acervo`, `criador`).
Ideia guardada pelo criador no Board continua sendo fonte válida, com origem
`criador`, e passa pelas mesmas regras.

### Pedido de vídeo com tema do criador

Segue rodízio e juiz, inclusive a regra de família: o criador não consegue
pedir um tema de uma família usada nos últimos `F` longos. Recusado, a sessão
fecha `concluida` sem vídeo (como já faz quando o acervo não sustenta) e a
mensagem ao criador diz a regra que travou e o que está livre.

### Vídeo do dia

Ciclo que termina sem o vídeo do dia por causa da variedade leva a causa no erro
da sessão (`eixo_repetido`, `autor_repetido`, `tema_parecido`,
`familia_repetida`), como já acontece com `acervo_indisponivel` e
`tema_nao_verificado`.

### O que o criador vê

"Por que este vídeo" ganha: origem da pauta, eixo, família de assunto, autores
principais, o estado do rodízio no momento da escolha e o veredicto do juiz (ou
"não julgada").

---

## Fase 2: Agentes e fila

### Os agentes

Cada agente é um tipo de sessão com prompt, lista de ferramentas, blocos de
contexto, orçamento, horário e regra de término próprios.

| Agente | Meta | Ferramentas (além das leituras do canal) | Roda | Termina bem quando |
|---|---|---|---|---|
| **Produtor** | um vídeo longo por dia | estado da variedade e reserva, `catalogo_acervo`, `pesquisar_demanda`, `verificar_tema`, `gerar_video`, `gravar_nota` | diário | gerou o longo do dia, ou a meta já estava cumprida. Sem vídeo com meta pendente: `falhou` / `sem_video_do_dia` com a causa |
| **Shorts** | um Short por dia, dentro do teto semanal | `propostas_short`, `aprovar_short`, `gerar_shorts_derivados` | diário | aprovou um Short, abriu um lote, ou não havia o que fazer (teto, sem longo concluído) |
| **Estudos** | estudar uma fatia por dia e registrar o que aprendeu | referências, `estudar_canal`, `estudar_video`, `buscar_videos`, `buscar_canais`, `ler_comentarios`, `registrar_analise`, `registrar_licao`, `gravar_nota` | diário | estudou um canal (coleta gravada) ou registrou a análise de um vídeo, ou não havia nada a estudar. Ferramentas de estudo todas recusadas: `falhou` / `sem_estudo` com a causa |
| **Experimentos** | manter o placar e propor mudanças de fluxo | `atualizar_placar`, `placar_experimentos`, `analise_fluxos`, `criar_fluxo`, `propor_promocao`, `gravar_nota` | semanal, no dia configurado | leu o placar; criar fluxo e propor promoção são opcionais |
| **Analista** | relatório do canal | `resumo_canal`, `detalhe_video`, `atualizar_placar`, `placar_experimentos`, `linha_do_tempo`, `gravar_nota`, `emitir_relatorio` | diário, por último | emitiu o relatório exatamente uma vez |

- **Fatia do Estudos**: por rodada, um canal da lista (nunca estudado ou estudado
  há mais de 7 dias) ou até dois vídeos que se destacaram num canal já estudado,
  o que estiver mais atrasado. Tamanho da fatia configurável.
- **Pedido de vídeo** vira uma rodada do Produtor sob demanda: a lista de
  ferramentas do Produtor sem `agendar_publicacao` (como `PEDIDO_VIDEO` hoje),
  continua extra (não cumpre a meta do dia, conta no teto semanal).
- **Conversa** continua como hoje: a Mente que fala com o criador, com as
  leituras de todos os agentes. Nesta fase não muda o que ela pode fazer.
- **Ciclo manual** deixa de existir; no lugar, "Rodar agora" por agente. Os
  tipos antigos (`ciclo_diario`, `ciclo_semanal`, `ciclo_manual`) continuam
  legíveis no Histórico.
- **Agendar até a Fase 4**: o Produtor agendado herda do ciclo de hoje a tarefa
  de agendar o que está liberado (`agendar_publicacao`), como dever secundário
  que não entra na regra de término. Na Fase 4 a ferramenta sai de todos os
  agentes e da conversa.
- As travas de hoje continuam por ferramenta: pausa conferida na chamada,
  limites diário e semanal na transação, `AVISO_DADOS`, `LIMITE_SAIDA`.

### Contexto e memória

- Cada agente recebe só os blocos de contexto da própria área (por exemplo, o
  Produtor não recebe o resumo de experimentos; o Shorts não recebe lições). É
  daí que sai a economia de tokens.
- Notas ganham o agente que as escreveu. Cada agente relê as próprias notas; o
  Analista e a conversa leem as de todos.
- Todo agente fecha com um resultado curto (o texto final da sessão). O Analista
  recebe no contexto o resultado de cada agente no dia, para o relatório dizer o
  que a Mente fez sem refazer o trabalho deles.
- O relatório continua sendo um por dia, agora do Analista. No dia do
  Experimentos, o relatório inclui o que mudou no placar.

### Fila

- Estado novo de sessão: **na fila**. O índice único de uma sessão
  `em_andamento` por canal não muda.
- Quem pede uma sessão (agendador, "Rodar agora", pedido de vídeo, conversa) com
  outra em andamento entra na fila em vez de receber 409. A resposta diz a
  posição e quem está rodando.
- As sessões deixam de rodar dentro do tique do agendador (hoje `_disparar`
  executa a sessão na própria thread do tique, que fica parada enquanto ela
  roda). Um executor da fila roda uma sessão por vez; o tique só enfileira o que
  está devido e serve de rede de segurança.
- A fila anda quando uma sessão fecha, sem esperar o próximo tique.
- **Ordem**: primeiro a chegar, primeiro a rodar, com uma exceção (decisão
  minha): conversa e pedido de vídeo do criador passam à frente de agentes
  agendados que ainda não começaram. Nunca interrompem a sessão em andamento.
- Um agente não entra duas vezes na fila: pedido repetido do mesmo agente com
  uma rodada dele na fila ou em andamento devolve a existente.
- Falha de uma sessão não esvazia a fila: a próxima começa normalmente.
- **Reinício da API**: sessão `em_andamento` órfã vira `falhou` / `interrompida`,
  como hoje. Sessão de agente que estava na fila roda se ainda for o mesmo dia
  local; senão fecha como `expirada`. Conversa e pedido de vídeo na fila são
  mantidos.
- O modelo e o preço da sessão são gravados quando ela é criada (na entrada na
  fila), como hoje no preparo.
- Pausa da Mente: agente na fila com a Mente pausada não roda (fecha
  `expirada`); conversa roda, com as regras de pausa de hoje.

### Agendador

- A marca `ultimo_ciclo_diario` por canal dá lugar a uma marca **por agente**:
  cada agente roda no máximo uma vez por dia local, e dia perdido não é
  recuperado, como hoje.
- Ordem do dia (padrão): Produtor, Shorts, Estudos, Experimentos (só no dia
  dele), Analista. O Produtor vai primeiro porque o teto diário de custo é
  compartilhado e o vídeo do dia é a meta principal; o Analista vai por último
  para relatar o dia.
- Horário de cada agente configurável; por padrão todos ficam devidos a partir de
  `FORGE_MENTE_CANAL_HORA_CICLO` e a fila os ordena.
- Cada agente pode ser desligado sozinho pelo painel (nasce ligado quando a Mente
  está ativa). Desligado não é agendado; "Rodar agora" continua valendo.
- O agendador continua lendo o modelo efetivo a cada disparo
  (`ModelosEfetivos`).

### Orçamento

- Tetos por rodada passam a ser por agente (ferramentas, tokens e custo), com
  padrão menor que o do ciclo de hoje. Valores iniciais são do construtor,
  escolhidos para a soma de um dia caber no teto diário, e devem ser revistos
  depois da primeira semana em produção.
- O teto diário de custo continua um só, compartilhado, conferido antes de cada
  chamada.
- `FERRAMENTAS_DE_FECHO` continuam valendo (nota e relatório rodam mesmo na
  resposta que estoura o teto).

### O que o criador vê

- **Linha de estado**: o agente em andamento e quantos estão na fila.
- **Hoje**: um bloco "Agentes", uma linha por agente:

  ```
  Produtor      concluído 06:04   Gerou "…" (reserva do acervo)      Rodar agora
  Shorts        concluído 06:07   Aprovou 1 Short de "…"             Rodar agora
  Estudos       na fila (2º)                                         —
  Experimentos  domingo                                              Rodar agora
  Analista      falhou 06:15      Teto de tokens                     Rodar agora
  ```

  Cada linha leva ao Histórico daquela rodada. Há o interruptor de ligar e
  desligar o agente.
- **Histórico**: filtro por agente, com os tipos antigos ainda listados.
- **Conversa e Pedir vídeo**: quando entram na fila, a tela diz "na fila, atrás
  de <agente>" e acompanha até começar.
- A linha do tempo do canal e os marcos de sessão passam a dizer o agente.

---

## Fase 3: Quadro de indicações

### A indicação

Uma indicação de pauta é um registro no banco com:

- tema curto, título provisório, promessa e ângulo;
- eixo (o que o juiz classificou);
- **origem**: `estudo`, `analise`, `reserva_acervo` ou `criador`;
- **evidência**: ids de lições, ids de vídeos estudados, o dado do canal que a
  motivou (vídeo, medida, período, amostra) e os sinais de demanda, o que houver;
- **verificação no acervo**: livros, autores com contagem, autor principal e
  data;
- **novidade**: veredicto do juiz, família de assunto e data;
- estado: `aberta`, `usada` (com a run), `reprovada` (pelo acervo ou por ser o
  mesmo assunto de um vídeo já feito, com o motivo), `descartada` (pelo criador)
  ou `vencida`.

Rodízio e família não reprovam indicação: são travas do momento, de janela
móvel. A indicação travada por eixo, autor ou família continua `aberta` e só
fica fora da lista do Produtor enquanto a trava durar. Só `tema_parecido`
(mesmo assunto) é definitivo.

### Quem indica

- **Estudos** indica a partir do que estudou: um tema que funcionou em outro
  canal e que o acervo sustenta, citando os vídeos estudados e as lições.
- **Analista** indica a partir do próprio canal: o que os dados mostram que
  funcionou ou o que o público pediu (comentários, demanda).
- A ferramenta de indicar só aceita tema **verificado e sustentado** naquela
  execução (a mesma regra de `tema_nao_verificado`), exige ao menos uma
  evidência conforme a origem (estudo: vídeo estudado ou lição; análise: dado do
  canal). Na entrada o juiz confere só o assunto e rotula a família e o eixo;
  a janela de família é conferida no consumo. Indicação com o mesmo assunto de
  um vídeo já feito é gravada como `reprovada`, para não ser proposta de novo.
- Tetos por rodada de indicações criadas (o construtor define, na casa de 3) e
  de indicações abertas por canal (na casa de 20), para o quadro não inchar.

### Como o Produtor consome

- O Produtor lê as indicações abertas já filtradas pelas travas de agora (eixo,
  autor e família, esta pelo rótulo gravado) e escolhe uma. A escolha é dele
  (qual tem melhor evidência e demanda); as travas são do código.
- `gerar_video` passa a exigir uma indicação. Antes da transação: validade da
  verificação e, para indicação julgada em outra execução, o juiz de novo, para
  assunto e família (outro vídeo pode ter saído desde a indicação). Na transação: indicação `aberta`, rodízio, família contra
  a janela e limites.
- **Verificação gravada vale por 7 dias** (configurável). Dentro do prazo o
  Produtor não verifica de novo; fora dele, verifica e atualiza a indicação.
- **Sem indicação aberta que passe**, o Produtor usa a reserva pelo acervo: cria
  ele mesmo uma indicação de origem `reserva_acervo` (verificada, julgada) e gera
  a partir dela. Assim toda run longa da Mente nasce de uma indicação.
- **Pedido de vídeo com tema** cria uma indicação de origem `criador` e segue o
  mesmo caminho. Recusada por qualquer regra (inclusive rodízio e família), ela
  fecha na hora como `reprovada` com o motivo: o pedido foi respondido e o tema
  não fica no quadro para ser gerado dias depois sem o criador pedir. Pedido com
  tema livre escolhe do quadro.
- **Ideia do Board**: o Produtor pode transformar uma ideia guardada pelo criador
  em indicação de origem `criador`, pelas mesmas regras. Travada só por rodízio
  ou família, essa fica `aberta` (o criador não está esperando resposta).
- Indicação aberta há mais de 30 dias (configurável) vira `vencida`.
- As lições citadas na indicação ganham a marca de aplicação em vídeo, como hoje
  em `gerar_video`.

### O que o criador vê

- Uma lista "Pautas indicadas" na página da Mente (o lugar exato é do
  construtor; a aba Estudos é a candidata natural): tema, origem, evidência com
  link, eixo, autores, veredicto do juiz e estado. O criador pode descartar uma
  indicação aberta; descartada não volta.
- "Por que este vídeo" passa a mostrar a indicação inteira: quem indicou, com
  que evidência, e por que ela passou no rodízio e no juiz.

---

## Fase 4: Agenda por código

Publicação agendada sem modelo e sem ciclo.

### O que entra

Run da Mente (marca `mente_canal` no snapshot), `completed`, sem upload iniciado
(sem `publicacao.json`, ou `falhou`), e **liberada**: fluxo `aprovado` no momento
da conferência, ou decisão `video` aprovada pelo criador. Longos e Shorts.
Run do criador nunca entra.

### Regra

- Título: o primeiro da embalagem.
- Data dos longos: o próximo dia sem longo agendado, no horário configurado
  (`FORGE_MENTE_CANAL_HORA_PUBLICACAO`, padrão 18, no fuso da Mente), respeitando
  a antecedência mínima e o limite semanal de publicações. Um longo por dia, do
  mais antigo ao mais novo. Sem vaga na janela, vai para a primeira data em que
  o limite permite.
- Data dos Shorts derivados: a data sugerida que a publicação de Short já calcula
  ([services/agenda_shorts.py](../../../src/forge/services/agenda_shorts.py)), só
  depois de o longo de origem ter vídeo no YouTube.
- Todas as recusas de `agendar_publicacao` de hoje continuam valendo e são
  conferidas pelo mesmo código: autor, run concluída, antecedência, recusa do
  criador, fluxo, já publicado, publicação em andamento, limite semanal, ordem
  do Short. Publicação é sempre agendada, nunca pública na hora.
- A credencial é a do dono da Mente, como nos ciclos.

### Quando roda

Uma varredura idempotente no tique do agendador da API (hoje a cada 60 s): acha
as runs liberadas sem agendamento e agenda uma por vez. Não depende de sessão,
de fila nem do worker, e não pode ficar parada enquanto uma sessão roda (a
Fase 2 já tira as sessões do tique; o envio ao YouTube também não roda nele).
Aprovar uma decisão `video` ou um fluxo faz efeito na varredura seguinte.

### Interruptor

- Por canal, **nasce desligado**, separado de ativar e pausar a Mente. Mente
  pausada também suspende a Agenda.
- Antes de ligar, a tela mostra a lista do que seria agendado e para quando.
  Ligar agenda essa lista em sequência, um por dia.
- Ligar e desligar gravam evento com a conta.

### Falhas

- Falha que pede o criador (`reconectar`, `cota_youtube`, título inválido,
  ordem do Short) aparece em "Precisa de você" na aba Hoje, com a run e o
  motivo.
- Depois de uma falha, a mesma run só é tentada de novo após uma espera (o
  construtor define, na casa de uma hora), para não bater no YouTube a cada
  minuto. Falha de uma run não trava as outras.
- Cancelar agendamento continua sendo do criador, pela página. Run com
  agendamento cancelado não é reagendada pela Agenda.

### O que sai

`agendar_publicacao` deixa de ser ferramenta dos agentes e da conversa. Com a
Agenda desligada
ninguém agenda pela Mente: o criador publica pela aba Publicação, como faz hoje.

---

## Restrições

- Prefixo `mente_canal` em tabelas, módulos e variáveis.
- Migrações a partir da v22, uma por fase quando a fase precisar.
- Testes sem rede e com modelo falso; os efeitos externos (acervo, juiz,
  YouTube, publicar) entram por `ExecutoresMente` e similares.
- Toda regra de limite e o rodízio são conferidos na transação que cria a run.
  Chamada de modelo (juiz) nunca roda dentro de transação.
- O Studio de produção roda da pasta principal; cada fase só sobe com o prod
  parado para a migração.

## O que fica para o construtor

- Nomes de tabelas, colunas, tipos de sessão, variáveis e códigos de erro além
  dos citados.
- Onde o histórico de pautas é guardado e como é preenchido para os longos
  antigos.
- O mecanismo que leva o eixo declarado até o nó `plan`.
- Qual modelo responde ao juiz de novidade, e o teto de tamanho da lista
  comparada.
- O mecanismo que leva as passagens verificadas até a pesquisa da run.
- Valores iniciais dos tetos por agente e os tamanhos de lista marcados como "na
  casa de".
- Textos dos prompts de cada agente, mantendo as regras de escrita do prompt de
  sistema atual.
- Layout exato dos blocos novos do painel, seguindo o que a página da Mente já
  usa.

## Como saber que deu certo

- **Fase 1**: em 14 dias de produção, nenhum eixo aparece em mais de dois longos
  seguidos, nenhum autor principal em mais de dois de sete, nenhum par de longos
  com o mesmo tema, e nenhuma família de assunto se repete dentro de cinco
  longos seguidos. O criador olha a lista de títulos e não vê "quase o mesmo
  nome".
- **Fase 2**: cada agente tem rodada própria no Histórico; a falha de um no dia
  não impede os outros; a soma de tokens do dia cai em relação ao ciclo único.
- **Fase 3**: há análises e lições novas toda semana, e a maioria dos longos
  nasce de indicação de estudo ou de análise, não da reserva.
- **Fase 4**: com a Agenda ligada, nenhuma run liberada passa de um dia sem data
  de publicação.
