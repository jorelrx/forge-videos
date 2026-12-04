# Analytics e Insights: gráficos, linha do tempo e análise por fluxo

Data: 2026-12-04. Estado: aprovada pelo criador em 2026-12-04.

Telas-modelo (HTML estático, dados reais do canal lidos em 04/12):
[Fluxos](2026-12-04-analytics-insights/tela-fluxos.html),
[Linha do tempo](2026-12-04-analytics-insights/tela-linha-do-tempo.html),
[Vídeo](2026-12-04-analytics-insights/tela-video.html). O criador aprovou essa
direção visual. Elas são a referência de aparência; o que este documento diz
vence a tela-modelo onde os dois discordarem.

## Intenção

O criador e a Mente do canal precisam olhar os dados de cada fluxo de geração e
decidir o que mudar nas instruções. Hoje não conseguem, por três motivos:

1. **O painel mostra pouco e mostra mal.** Não existe biblioteca de gráficos
   nem componente compartilhado. Há três gráficos de dados no painel inteiro
   (barras diárias em Vídeos e insights, curva de views e heatmap na aba
   Estudos). A aba Experimentos é só texto. A retenção do vídeo é uma tabela
   escondida num `<details>`.
2. **O que cada fluxo tenta mover não é medido.** O placar guarda views em D+7
   e D+28 e o percentual assistido. O fluxo Comentários existe para gerar
   comentário e o placar não conta comentários. O fluxo Gancho inicial existe
   para segurar a abertura e nada olha os primeiros 30 s. Os dados de produção
   (rodadas de revisão, notas do revisor, falhas, tempo por etapa) existem em
   toda execução e ninguém os soma por fluxo.
3. **Não existe um lugar que conte o que o Studio fez.** A Atividade só existe
   em Produção e é o log cru das execuções (13 mil eventos). O que a Mente faz
   fica na aba Log, as decisões em outra aba, e publicação e lotes de Shorts
   não deixam histórico nenhum.

O criador pediu gráficos, tabelas, uma linha do tempo do que foi feito e um
front-end de nível profissional.

### O que os dados dizem hoje (04/12)

Isto define a ordem do trabalho. O canal tem 55 vídeos no catálogo, 15 deles
gerados pelo forge. Vídeos longos com D+7 lido: Padrão 4, Gancho inicial 1,
Comentários 0. Cada vídeo tem entre 3 e 97 views no total e todos têm 0
comentários. Com esse volume, nenhum gráfico de audiência separa um fluxo do
outro, e vai continuar assim por semanas. Os dados de produção, ao contrário,
existem para as 20 execuções. Por isso a análise de produção vem antes da de
audiência, e toda tela de audiência tem de mostrar a amostra pequena com
honestidade em vez de sugerir um vencedor.

## Objetivos

- Uma base de gráficos e tabelas própria do painel, usada por todas as telas
  novas, com aparência e comportamento consistentes.
- Uma **linha do tempo do canal**: os marcos do que o criador fez, do que a
  Mente fez e do que a máquina terminou, em ordem, com filtro e paginação.
- Uma tela **Fluxos** que compara os fluxos na produção e na audiência, com
  cada vídeo visível como ponto.
- Histórico de métricas por vídeo guardado no banco (hoje só existe o último
  retrato), incluindo as que faltam: curtidas, comentários, compartilhamentos,
  inscritos, origem do tráfego e retenção na abertura.
- Vídeos e insights redesenhado em cima disso, com a curva de retenção
  desenhada.
- Cada conjunto de dados novo tem uma ferramenta de leitura compacta para a
  Mente, para os dois analisarem a mesma coisa.
- Toda tela diz de onde veio cada número e quando foi lido.

## Fora do escopo

- Biblioteca de gráficos de terceiros (ver Abordagens).
- Tema claro. O painel é só escuro e continua assim.
- Mexer na Atividade de Produção: ela segue como log cru e ao vivo das
  execuções.
- Mover Aprovar e Rebaixar para a tela Fluxos. As decisões continuam na aba
  Experimentos da Mente; as duas telas se ligam por link.
- Editar instruções de fluxo por alguma tela nova. Fluxo personalizado é
  imutável; mudar é criar outro, como hoje.
- A Mente mudar fluxo sozinha. Ela continua só propondo; quem aprova é o
  criador.
- Receita, demografia, país e dispositivo.
- Registrar chamadas do Board, dos lotes de Shorts e da Mente no log de
  chamadas (continua como está).
- Migrar a curva de views e o heatmap da aba Estudos para os componentes novos.
  Eles só passam a usar os tokens de tinta de gráfico.

## O que tornaria isto um fracasso mesmo funcionando

- Um gráfico que aponta um fluxo vencedor com amostra abaixo de 3 vídeos.
- Longo e Short na mesma escala.
- Média ou mediana desenhada sem os pontos que a compõem.
- A linha do tempo virar um segundo log cru, com 4 mil linhas de
  `item.planned`.
- Uma tela nova que demora ou falha porque foi buscar o YouTube dentro da
  requisição (o proxy do Next corta em 30 s).
- Dois números diferentes para a mesma coisa em duas telas.
- Chamar o heatmap de retenção ou a demanda de volume de busca. Os rótulos
  obrigatórios de `domain/mente_canal_demanda.py` continuam valendo.

## Restrições

- **Next 16 com mudanças incompatíveis.** `web/AGENTS.md` manda ler o guia em
  `web/node_modules/next/dist/docs/` antes de escrever código do painel.
- **Nada síncrono com o YouTube numa rota de leitura.** Coleta roda em tarefa
  de fundo pelo mecanismo `leitura()` (`repositories/observacoes_canal.py`),
  que já faz cache com revalidação.
- **A Mente lê pouco.** Toda ferramenta nova devolve formato compacto, passa
  por `LIMITE_SAIDA` e leva `AVISO_DADOS` quando há texto de terceiros.
- **Migrações do SQLite são lineares.** O esquema está na v16
  (`LATEST_SCHEMA_VERSION` em `repositories/migrations.py`). Cada projeto que
  cria tabela sobe uma versão.
- **Registro nunca derruba a ação.** Falha ao gravar um marco, uma métrica ou
  um resumo vira log estruturado, e a ação que o gerou segue.
- **Testes sem rede e com modelo falso**, como o resto do projeto.
- **Convenções do repositório:** nomes de domínio em português, `structlog`
  com campos chave=valor, nenhum f-string em log.

## Abordagens

### Gráficos: biblioteca ou componentes próprios

1. **Biblioteca (Recharts, visx, ECharts).** Entrega eixos, dicas e animação
   prontos. Custa uma dependência grande num painel que hoje não tem nenhuma de
   interface, exige domar o estilo padrão dela até caber nos tokens do painel,
   e não traz as duas formas de que este projeto mais precisa (faixa de pontos
   por linha e curva com faixas de seção).
2. **Componentes próprios em SVG.** O painel já desenha SVG à mão em três
   lugares. São seis formas simples, todas com dados pequenos (dezenas de
   pontos). Fica tudo nos tokens do painel e sem dependência.
3. **Canvas.** Só compensa com milhares de pontos. Não é o caso.

**Escolhida: 2.** Decisão do autor da spec, já que o criador falou de resultado
e deixou o como.

### Linha do tempo: de onde vêm os marcos

1. **União na leitura** das tabelas que já existem. Não grava nada novo, mas
   não entrega o pedido: publicação guarda só o último estado, lotes de Shorts
   não emitem evento, propostas de Short não têm data, não existe evento de
   execução falha, e os eventos da Mente só saem os 50 últimos sem paginação.
2. **Diário novo**, gravado em cada ação, só daqui para frente. Simples de
   consultar e paginar, mas a tela nasce vazia.
3. **Diário novo mais preenchimento do passado**, com chave determinística para
   as duas escritas não duplicarem.

**Escolhida: 3.**

### Análise de produção por fluxo: calcular quando

1. **Calcular na leitura.** Lê os arquivos de todas as execuções a cada
   requisição. Serve hoje (20 execuções), piora a cada vídeo.
2. **Gravar no fim da execução**, por um gancho no worker. Mexe no caminho
   crítico da produção e não cobre as execuções antigas.
3. **Resumo por execução em tabela, calculado na leitura quando falta ou está
   velho.** Cobre o passado sem preenchimento à parte e não toca o worker.

**Escolhida: 3.**

### Métricas por vídeo: guardar o quê

1. **Continuar com o cache do último relatório** (`leituras_canal.dados`). Não
   dá série histórica nem comparação entre vídeos sem refazer consultas.
2. **Uma linha por vídeo e por dia**, lida do Analytics com `dimension=day`.
   Uma consulta por vídeo traz todos os dias e todas as métricas, o Analytics
   responde períodos passados, então o histórico inteiro pode ser lido de uma
   vez. As janelas fechadas D+7 e D+28 continuam lidas por uma consulta de
   total cada, como hoje, com mais métricas.

**Escolhida: 2.**

## Fontes de dados

Este é o mapa completo. "Existe" quer dizer que o dado já está guardado e basta
ler. A coluna Projeto diz onde ele entra.

| Dado | Fonte | Situação | Projeto |
|---|---|---|---|
| Fluxo, versão, formato e autor da execução | `runs.config_snapshot_json` (`fluxo_geracao`, `formato`, `mente_canal`); versão por `versao_fluxo` | Existe | 3 |
| Estado, falha e datas da execução | `runs` (`status`, `failure_code`, `created_at`, `finished_at`) | Existe | 2, 3 |
| Tempo e reinícios por etapa | Eventos `stage.started`, `stage.succeeded`, `stage.failed`, `run.paused` e `run.interrupted` (`events`). `stage_runs` não serve: retomar zera `started_at` e `finished_at` na mesma linha | Existe | 3 |
| Rodadas de revisão | Contagem de `04-review-rN.md` na pasta da execução | Existe | 3 |
| Notas do revisor por dimensão e seção | Linhas `- [dimensao] ...` de `04-review-rN.md`; `estruturado` da chamada de revisão quando há registro de chamadas | Existe (seção só desde 28/11) | 3 |
| Reescritas e voltas à pesquisa | Contagem de `03-write-rN.md` contra a de revisões | Existe | 3 |
| Achados graves dos gates e total de palavras | Evento `stage.result` (`gate.findings`, `gate.metrics`) | Existe | 3 |
| Avisos dos gates e da embalagem | Não são guardados hoje | Passa a guardar, só daqui para frente | 3 |
| Tokens e chamadas ao modelo | `<run>/chamadas/*.json` (`tokens`, `tentativas`) | Existe desde 28/11 | 3 |
| Sessões, custo e ferramentas da Mente | `mente_canal_sessoes` | Existe | 2 |
| Ações do criador na Mente | `mente_canal_eventos` | Existe | 2 |
| Decisões | `mente_canal_decisoes` | Existe | 2 |
| Fluxos criados e decididos | `mente_canal_fluxo_versoes` | Existe | 2 |
| Pautas aprovadas | `aprovacoes_pauta` | Existe | 2 |
| Lotes de Shorts | `shorts_lotes` (`criado_em`, `concluido_em`) | Existe; propostas não têm data | 2 |
| Envio e agendamento no YouTube | `video/publicacao.json` | Só o último estado, sem autor | 2 |
| Views, minutos, duração média, % assistido por dia, por vídeo | YouTube Analytics `reports.query`, `dimensions=day`, `filters=video==ID` | Lido hoje, guardado só o último retrato | 4 |
| Totais de uma janela fechada (D+7, D+28), por vídeo | Mesma API, uma consulta sem dimensão por janela | Lido hoje (views e % assistido), guardado em `mente_canal_janelas` | 4 |
| Totais e série diária do canal | Mesma API, sem filtro de vídeo, cache por período em `leituras_canal` | Lido hoje (views e minutos) | 5 |
| Views engajadas, curtidas, comentários, compartilhamentos, inscritos ganhos e perdidos por dia | Mesma consulta, métricas `engagedViews`, `likes`, `comments`, `shares`, `subscribersGained`, `subscribersLost` | Coleta nova, confirmada na documentação | 4 |
| Curva de retenção | Analytics `audienceWatchRatio` por `elapsedVideoTimeRatio` (100 pontos, um vídeo por consulta) | Lida hoje, não guardada | 4 |
| Retenção relativa a vídeos parecidos | Analytics `relativeRetentionPerformance`, na mesma consulta | Coleta nova | 4 |
| Origem do tráfego | Analytics `dimensions=insightTrafficSourceType`, métricas `views`, `estimatedMinutesWatched` | Coleta nova, confirmada na documentação | 4 |
| Duração e formato de todo vídeo do catálogo | Data API `videos.list` (`contentDetails`), 1 unidade por 50 vídeos, guardado em `mente_canal_formatos_video` | Lido hoje só para vídeos sem execução | 4 |
| Retenção na abertura | Calculada da curva e da duração | Cálculo novo | 4 |
| Seções do roteiro no tempo do vídeo | `capitulos` de `video/embalagem.json` (`secao`, `inicio_segundos`), com `capitulos_estimados` falso | Existe para execuções com montagem | 5 |
| Impressões e taxa de cliques | Não existem em `reports.query`. Existem na Reporting API em lote, relatório `channel_reach_basic_a1`, desde 15/01/2026 | Depende de um teste (ver Projeto 4) | 4 |
| Totais vitalícios de views, curtidas e comentários | `catalogo_canal` (Data API) | Existe | 5 |
| Medição manual | `video/desempenho.json` | Existe; nenhuma gravada até hoje | 5 |

Conferido na documentação oficial do Google em 04/12/2026 (páginas de métricas,
dimensões, relatórios de canal e histórico de revisões do YouTube Analytics, e
relatórios de canal da Reporting API). Duas ressalvas dessa conferência: a
página de relatórios de canal foi lida em parte, e os nomes das colunas de
alcance vieram da página de relatórios, não da de métricas da Reporting API.
Por isso o Projeto 4 começa por uma consulta real de leitura antes de fixar o
esquema.

### Mudanças do YouTube que afetam comparação

- 31/03/2025: nos Shorts, `views` passou a contar cada início ou repetição.
  `engagedViews` guarda o método antigo.
- 27/08/2026: `views` conta a partir do início da reprodução em todos os
  formatos. `engagedViews` não mudou.
- 16/11/2026: co-views (várias pessoas na mesma TV) entram em `views` e em
  minutos assistidos.
- O Analytics tem atraso de processamento de 48 a 72 horas.

Consequência: `views` de vídeos publicados antes e depois de 16/11/2026 não se
comparam direto. O Projeto 4 guarda as duas contagens. As telas usam `views`
por padrão, porque é o número que o criador vê no YouTube Studio, mostram
`views engajadas` na tabela e marcam 16/11/2026 nos gráficos de série que
atravessam essa data. Decisão do autor da spec.

## Projeto 1: base de gráficos e tabelas

Tudo depende deste. Não cria tela nova; entrega os componentes e migra o
gráfico diário existente como prova.

### Tinta de gráfico

Os matizes atuais do painel reprovam como preenchimento de gráfico: o validador
de paleta acusa todos fora da faixa de luminosidade (ficam entre 0,73 e 0,87;
a faixa para fundo escuro é 0,48 a 0,70) e montagem e validação próximas demais
uma da outra. Os tokens existentes não mudam. Entram tokens novos em
`web/app/globals.css`, com os mesmos matizes um degrau abaixo:

| Token | Valor | Uso |
|---|---|---|
| `--mark` | `#00aeb5` | série única ou em destaque (matiz do acento) |
| `--mark-crit` | `#e94f55` | marca de falha, sempre com forma e rótulo |
| `--mark-neutral` | `#6f7389` | séries de contexto |
| `--grid` | `#21243c` | linhas de grade |
| `--axis` | `#373a57` | linha de base |
| `--e-pesquisa` | `#ca8a00` | etapa Pesquisa |
| `--e-roteiro` | `#886acf` | etapa Roteiro e plano de mídia |
| `--e-audio` | `#db5fa1` | etapa Áudio |
| `--e-imagens` | `#2f8adc` | etapa Imagens |
| `--e-montagem` | `#00b593` | etapa Montagem |

As cinco cores de etapa, nessa ordem, passaram em todas as verificações contra
a superfície `#13152a` (`--surface`): faixa de luminosidade, croma, separação
para daltonismo (pior par vizinho 8,4), separação em visão normal (16,0) e
contraste. Trocar a ordem ou acrescentar uma sexta exige rodar o validador de
novo. Preparação e Validação somam menos de 0,1 min e ficam fora do gráfico
empilhado; a tabela mostra as oito etapas.

### Regras de desenho (valem para todo gráfico do painel)

- **A forma vem antes da cor.** Um número só é um indicador, não um gráfico de
  uma barra.
- **Identidade nunca só pela cor.** Fluxos são linhas rotuladas, não cores.
  Dois ou mais séries têm legenda.
- **Um eixo por gráfico.** Duas medidas de escalas diferentes viram dois
  gráficos.
- **Marcas finas:** barra de até 24 px, ponta arredondada em 4 px do lado do
  dado e reta na base; linha de 2 px; ponto de raio 5 com anel de 2 px na cor
  da superfície; área a 10% de opacidade; 2 px de superfície entre trechos
  empilhados.
- **Grade e eixos discretos**, traço contínuo de 1 px, nunca tracejado.
- **Texto usa os tokens de texto**, nunca a cor da série.
- **Rótulo direto só no que importa** (extremo, fim, mediana). O resto fica no
  eixo, na dica e na tabela.
- **Dica ao passar o mouse e no foco do teclado**, com o valor em destaque e o
  rótulo depois. Área de acerto de pelo menos 24 px. Em linha, uma mira
  vertical acha o ponto mais próximo.
- **Todo gráfico tem a tabela equivalente** atrás de "Ver como tabela". A dica
  nunca é o único caminho para um valor.
- **Amostra sempre visível:** todo agregado mostra `n`. Mediana só é desenhada
  com 3 ou mais pontos. A confiança continua limitada por código
  (`limitar_confianca`).
- **Longo e Short nunca na mesma escala.** O filtro de formato escolhe um.
- **Dado inventado não entra.** Fonte sem coleta mostra o estado vazio com o
  motivo.
- **Rodapé de fonte** em todo painel: de onde veio e quando foi lido.

### Componentes (`web/components/graficos/`)

| Componente | O que é |
|---|---|
| `PainelGrafico` | Moldura: título, subtítulo, legenda, corpo, rodapé com Fonte e "Ver como tabela" |
| `Indicador` | Rótulo, valor, detalhe, variação opcional e minigráfico opcional |
| `GraficoFaixa` | Um ponto por item, uma linha por grupo; empilha pontos de mesmo valor; marca de falha; traço de mediana; linha de referência |
| `GraficoBarrasEmpilhadas` | Barras horizontais empilhadas, uma por grupo, total na ponta |
| `GraficoColunas` | Colunas por dia, uma ou duas séries empilhadas |
| `GraficoLinha` | Linha com área, mira, marcadores verticais rotulados e faixas de fundo |
| `GraficoBarrasOrdenadas` | Barras horizontais de um matiz só, da maior para a menor |
| `Minigrafico` | Linha de 12 a 30 pontos sem eixos |
| `TabelaDados` | Tabela ordenável por coluna, números alinhados à direita, cabeçalho fixo, linha clicável opcional |
| `FiltrosPainel` | Linha única de filtros acima do conteúdo: período, formato, autor |
| `Dica` | Dica única por gráfico, posicionada dentro do painel |

As funções puras ficam em `web/lib/graficos.ts`: escala linear, marcas de eixo
em números redondos, mediana, empilhamento de pontos, formato compacto de
número e de duração em português. Elas têm teste próprio.

Enquanto os dados recarregam, o gráfico mantém o desenho anterior com opacidade
reduzida. Sem esqueleto e sem salto de layout.

### Entrega do Projeto 1

- Tokens, componentes, funções puras e testes.
- `SerieDiaria` (`web/components/leitura-insights.tsx`) passa a usar
  `GraficoColunas`, sem mudar os dados nem o comportamento do alternador.
- A curva de views e o heatmap da aba Estudos trocam as cores fixas por
  `--mark`.

## Projeto 2: linha do tempo do canal

### Diário

Tabela nova `atividades` (migração v17):

| Coluna | Tipo | Nota |
|---|---|---|
| `id` | inteiro, autoincremento | cursor de paginação |
| `chave` | texto, único | idempotência entre escrita ao vivo e preenchimento |
| `canal_id` | texto | |
| `tipo` | texto | conjunto fechado (abaixo) |
| `categoria` | texto | `producao`, `publicacao`, `mente`, `decisao`, `fluxo`, `estudo` |
| `ator` | texto ou nulo | `criador`, `mente`, `sistema`; nulo quando o passado não registrou |
| `conta_id` | texto ou nulo | quem fez, quando foi o criador |
| `run_id`, `sessao_id`, `fluxo_id`, `versao` | texto ou nulo | ligações para os links da tela |
| `titulo` | texto | frase curta do marco, já pronta para exibir |
| `detalhe_json` | texto | campos extras do tipo |
| `estado` | texto ou nulo | `ok`, `falha`, `atencao` |
| `ocorrido_em` | texto ISO em UTC | |
| `origem` | texto | `ao_vivo` ou `retroativo` |

Índices: `(canal_id, ocorrido_em DESC, id DESC)`, `(canal_id, categoria,
ocorrido_em)` e `(run_id)`.

A linha do tempo mostra **marcos**, não eventos crus. O conjunto de tipos é
fechado e mora em `domain/atividade.py`; tipo desconhecido levanta em vez de
passar em silêncio.

| Categoria | Tipos | Ponto de escrita |
|---|---|---|
| Produção | `video.criado`, `video.concluido`, `video.falhou`, `video.cancelado`, `video.editado`, `etapa.refeita` | `ControlPlaneService.enfileirar`, fecho da execução no worker, a decisão de conflito de pauta em `control_plane.py` (único caminho que leva a `cancelled`; não existe comando de cancelar), `editar_run`, retry de etapa |
| Publicação | `publicacao.enviada`, `publicacao.agendada`, `publicacao.falhou`, `publicacao.agendamento_cancelado`, `desempenho.registrado` | `services/publicacao.py` ao concluir ou falhar o envio, `marcar_agendamento_cancelado`, `salvar_medicao` |
| Produção | `shorts.lote_gerado`, `shorts.lote_falhou`, `shorts.proposta_aprovada`, `shorts.proposta_descartada` | `services/shorts.py`; o descarte passa pela rota (`api/routes/shorts.py`) direto ao repositório, então o marco é gravado ali |
| Produção | `pauta.aprovada` | `BoardRepository.aprovar` e `aprovar_pela_mente` |
| Mente | `mente.ativada`, `mente.pausada`, `mente.retomada`, `mente.sessao_concluida`, `mente.sessao_falhou`, `mente.orcamento_esgotado` | ativar, pausar, retomar e `fechar_sessao` |
| Decisão | `decisao.criada`, `decisao.aprovada`, `decisao.recusada`, `decisao.dispensada` | `criar_decisao` (só quando cria de fato) e `resolver_decisao` |
| Fluxo | `fluxo.criado`, `fluxo.aprovado`, `fluxo.rebaixado` | criação de fluxo pelo criador e por `criar_fluxo`, `ExperimentosMente.decidir` |
| Estudo | `referencia.adicionada`, `referencia.aceita`, `referencia.descartada`, `referencia.removida`, `licao.registrada` | rotas de referências e `registrar_licao` |

Sessões do tipo `conversa` não viram marco: são perguntas do criador, e a aba
Perguntar à Mente já as mostra.

Quem envia ao YouTube passa a ser gravado: o marco de publicação leva o `ator`
e a `conta_id` de quem pediu o envio.

### Escrita

`services/atividades.py` tem uma função só, `registrar`, com `INSERT OR IGNORE`
pela `chave`. Regras:

- Quando a ação roda numa transação, grava na mesma conexão, sob `SAVEPOINT`,
  para um erro de inserção não contaminar a transação da ação. É o caso do
  worker: ele fecha etapa e execução dentro de `db.transaction(immediate=True)`,
  e uma segunda conexão ali esperaria a trava de escrita até o tempo limite e
  perderia o marco.
- Só abre conexão curta própria quando não há transação aberta (publicação,
  que grava em arquivo).
- Qualquer `sqlite3.Error` vira log `atividade_nao_registrada` e a ação segue.
- A `chave` é `<tipo>:<identificador natural>`. Onde o mesmo marco pode se
  repetir na mesma execução (falha, nova tentativa, outra falha), a chave leva
  também o instante: `video.falhou:<run_id>:<finished_at>`.

### Preenchimento do passado

`services/atividades_retroativas.py`, idempotente, roda uma vez na subida da
API depois das migrações. Lê `runs`, `commands`, `shorts_lotes`,
`mente_canal_sessoes`, `mente_canal_eventos`, `mente_canal_decisoes`,
`mente_canal_fluxo_versoes`, `aprovacoes_pauta` e os `publicacao.json`
concluídos, com `origem='retroativo'`. Limites assumidos:

- Publicação antiga entra com um marco só (o último estado) e `ator` nulo.
- Propostas de Short antigas não entram, porque não têm data.
- Execução com `canal_id` nulo fica de fora, com a contagem no log.

### API

- `GET /api/canais/{canal}/atividades?antes=&depois=&limite=&categoria=&ator=&de=&ate=`
  devolve `{itens, proximo}`. `antes` pagina para o passado; `depois` traz o que
  chegou desde o último `id` visto. `limite` até 200.
- `GET /api/canais/{canal}/atividades/resumo?de=&ate=` devolve, por dia local,
  a contagem por tipo e os vídeos gerados (concluídos e falhos) para o gráfico
  do topo. O dia local usa `mente_canal_fuso` (padrão `America/Sao_Paulo`).

As duas rotas ficam sob `exigir_canal` e leem só o banco.

### Tela

Página `web/app/canais/[canal]/linha-do-tempo`, entrada "Linha do tempo" no
grupo Acompanhar da barra lateral. Conforme a tela-modelo:

- Filtros numa linha: período, tipo (por categoria) e autor.
- Gráfico "Vídeos gerados por dia" (`GraficoColunas`, concluído e falhou).
- Marcos agrupados por dia, cada dia com o resumo vindo de `/resumo`.
- Cada marco: hora, categoria, título, detalhe, estado e autor. Clicar leva à
  execução, à sessão no Log da Mente, à decisão ou ao fluxo.
- Marcos vizinhos do mesmo tipo e autor dentro de 5 minutos viram uma linha
  ("2 vídeos entraram na fila"). O agrupamento é função pura do painel.
- Atualização por consulta a cada 15 s com `depois=<último id>`. Sem SSE novo.
- "Carregar mais" pagina para o passado.

### Ferramenta da Mente

`linha_do_tempo(desde, ate, categoria, limite)`: leitura, disponível em toda
sessão, inclusive pausada. Devolve `tipo`, `ocorrido_em`, `ator`, `titulo` e os
identificadores, até 50 marcos, sob `AVISO_DADOS` e `LIMITE_SAIDA`.

## Projeto 3: análise por fluxo, lado produção

### Resumo por execução

Tabela nova `producao_runs` (migração v18): `run_id` (chave), `canal_id`,
`fluxo_id`, `versao`, `formato`, `autor`, `terminou_em`, `dados_json`,
`calculado_em`. O resumo é calculado na leitura para toda execução em estado
final que ainda não tem linha, ou cuja `terminou_em` difere de
`runs.finished_at` (execução retomada e terminada de novo).

Conteúdo de `dados_json`:

| Campo | Origem |
|---|---|
| `status`, `falha_codigo`, `falha_etapa` | `runs` e `stage_runs` |
| `rodadas_revisao` | contagem de `04-review-rN.md` |
| `reescritas` | contagem de `03-write-rN.md` |
| `notas`: lista de `{dimensao, secao}` | arquivos de revisão; `secao` só quando há chamada registrada |
| `palavras` | `gate.metrics.palavras_total` do último `stage.result` de roteiro |
| `achados`: códigos graves por etapa | eventos `stage.result` |
| `avisos`: códigos de aviso | `gate.metrics.avisos`, só daqui para frente |
| `reinicios` | por etapa, eventos `stage.started` além do primeiro (cobre nova tentativa e retomada) |
| `minutos_por_etapa` | soma dos intervalos de cada `stage.started` até o fecho da mesma etapa (regra abaixo) |
| `minutos_maquina`, `minutos_parede` | soma das etapas; `finished_at` menos `created_at` |
| `tokens_entrada`, `tokens_saida`, `chamadas` | `chamadas/*.json`; nulo quando a pasta não existe |

Custo em dólar não entra: os providers de assinatura não têm preço por token.
A tela mostra tokens e tempo.

O tempo vem dos eventos e não de `stage_runs` porque retomar uma execução zera
`started_at` e `finished_at` na mesma linha, sem criar tentativa nova: o tempo
gasto antes de uma pausa ou queda some. O banco tem 21 retomadas aplicadas em
20 execuções.

**Regra do intervalo**, por `stage_run_id`: abre em `stage.started` e fecha em

- `stage.succeeded` ou `stage.failed` da mesma etapa, no horário do evento;
- `run.paused`, no horário do evento;
- `run.interrupted`, **no horário do último evento daquela etapa antes dele**.
  A interrupção é carimbada quando o Studio se recupera, não quando caiu:
  fechar no horário dela engole horas paradas (uma execução dava 1.189 min em
  vez de 118).

Intervalo que nunca fecha é descartado. A regra foi rodada nas 20 execuções em
04/12: todas têm `stage.started` com `stage_run_id`, e o resultado nunca fica
abaixo do de `stage_runs`. Com etapas em paralelo (Áudio e Imagens), o tempo de
máquina pode passar do tempo de parede; é esperado. Os tempos da tela-modelo
já usam esta regra.

**Um número só para o tempo do fluxo.** O "tempo de máquina" de um fluxo é a
mediana dos totais por vídeo. A soma das medianas por etapa dá outro valor
(Padrão: 122 min contra 118 min), então o gráfico por etapa não imprime total na
ponta da barra e diz no subtítulo que cada trecho é a mediana daquela etapa.
O total aparece só no indicador e na tabela.

**Dimensões das notas do revisor.** `Nota.dimensao` é texto livre: as 128
notas em disco usam 13 rótulos, entre eles "story / retention" e "canal —
aderência à pauta". A análise normaliza para um conjunto fechado em
`domain/analise_fluxos.py`: `fact_check`, `story`, `retention`, `canal`,
`pauta`, `fluxo`, `outras`. Regra: minúsculas, corta o que vem depois de "—",
separa por "/" e por " e ", e mapeia "fluxo de geração" para `fluxo` e
"aderência à pauta" para `pauta`. Cada parte reconhecida conta uma vez por
nota; nota sem parte reconhecida conta em `outras`. Restringir o prompt ou o
esquema do revisor fica fora do escopo, porque mexe no núcleo do roteiro.

### Avisos passam a ser guardados

Hoje o executor de roteiro descarta os achados de aviso e a embalagem aprovada
não guarda o relatório. Mudança pequena: `gate.metrics` ganha `avisos`
(`{codigo: contagem}`) no roteiro, e o gate de `plano_midia` ganha
`embalagem_tentativas` e `embalagem_avisos`. `gate.findings` não muda, para
nada que hoje trata achado como bloqueio mudar de comportamento. Vale só para
execuções novas.

### Agregação

Função pura em `domain/analise_fluxos.py`, um grupo por (fluxo, versão,
formato): gerados, concluídos, falhas por código, medianas de rodadas, de tempo
e de tokens (cada uma com seu `n`), mediana de minutos por etapa, notas do
revisor por dimensão (contagem e por vídeo) e a lista de pontos, um por
execução. A versão só aparece na tela quando o fluxo tem mais de uma.

### API

`GET /api/canais/{canal}/fluxos/analise?formato=longo|short&de=&ate=&autor=`
devolve `{resumo, canal, fluxos}`. Cada fluxo traz identidade (`fluxo_id`,
`versao`, `nome`, `estado`, `origem`, `atual`), o bloco `producao`, os `pontos`
e o bloco `publico`, que neste projeto usa `calcular_placar` com as métricas
que ele já tem. Lê o banco, os arquivos das execuções que ainda não têm resumo
e, como o placar já faz hoje, o `publicacao.json` de cada execução do canal.

**Os filtros valem para a tela inteira.** Formato, período e autor escolhem o
conjunto de execuções (o período filtra pela data de criação da execução, no
fuso `mente_canal_fuso`), e produção e público são calculados sobre esse mesmo
conjunto; a mediana desenhada é sempre a dos pontos visíveis. A mediana do
canal usada como referência continua sendo a de todos os vídeos do formato.
Sem filtro de período e de autor, os números batem com os da aba Experimentos,
que não tem filtro.

### Tela

Página `web/app/canais/[canal]/fluxos`, entrada "Fluxos" no grupo Acompanhar.
Conforme a tela-modelo:

- Filtros: formato, período, autor.
- Indicadores: gerados, concluídos, rodadas de revisão, tempo de máquina.
- "Rodadas de revisão até o roteiro passar" (`GraficoFaixa`): um ponto por
  vídeo, falha marcada com forma própria, mediana com 3 ou mais.
- "Tempo de máquina por etapa" (`GraficoBarrasEmpilhadas`): mediana de cada
  etapa, sem total na ponta (a tela-modelo mostra o total; este documento
  vence).
- "Notas do revisor por dimensão" (`GraficoBarrasOrdenadas`), com o fluxo
  escolhido num seletor: mostra o que o revisor mais cobra naquele fluxo. Não
  está na tela-modelo; é o gráfico que liga o dado à mudança de instrução.
- "Público: views nos 7 primeiros dias" (`GraficoFaixa` com a mediana do canal
  como referência) e o aviso de amostra.
- "Resumo por fluxo" (`TabelaDados`).
- Clicar num fluxo abre o detalhe: as instruções, as versões, a tabela de
  execuções com link, as falhas por código e as notas do revisor.

A aba Experimentos da Mente ganha o link "Ver análise completa", e a tela
Fluxos mostra o estado de cada versão com link para decidir lá.

### Ferramenta da Mente

`analise_fluxos(formato)`: leitura, toda sessão. Por versão: contagens,
medianas com `n`, falhas por código, as cinco dimensões de nota mais frequentes
e a confiança. Sem instruções nem listas de execuções. O prompt do ciclo
semanal passa a mandar ler `analise_fluxos` antes de `criar_fluxo`.

## Projeto 4: histórico de métricas por vídeo

### Primeiro passo: consulta real

A primeira tarefa do plano é uma leitura de verdade no canal, só de consulta,
com a credencial já vinculada: uma `reports.query` por dia com as dez métricas
(`views`, `engagedViews`, `estimatedMinutesWatched`, `averageViewDuration`,
`averageViewPercentage`, `likes`, `comments`, `shares`, `subscribersGained`,
`subscribersLost`), uma sem dimensão para uma janela fechada, uma de origem do
tráfego e uma de retenção com `relativeRetentionPerformance`. Confirma nomes,
formato da resposta e o que vem vazio num canal pequeno. O esquema abaixo é
provisório até essa leitura; ela não grava nada no YouTube e roda quando o
criador der o sinal.

### Tabelas (migração v19)

- `metricas_video_dia`: chave `(canal_id, video_id, dia)`; colunas `views`,
  `views_engajadas`, `minutos`, `duracao_media_s`, `percentual_assistido`,
  `curtidas`, `comentarios`, `compartilhamentos`, `inscritos_ganhos`,
  `inscritos_perdidos`, `impressoes` e `ctr` (nulas até haver fonte),
  `lido_em`.
- `retencao_video`: chave `(canal_id, video_id, ponto)` com `ponto` de 1 a 100;
  colunas `proporcao`, `relativa`, `lido_em`.
- `trafego_video`: chave `(canal_id, video_id, origem)`; colunas `views`,
  `minutos`, `inicio`, `fim`, `lido_em`.
- `videos_coleta`: chave `(canal_id, video_id)`; colunas `dias_lidos_ate`,
  `retencao_abertura`, `retencao_lida_em`, `trafego_lido_em`.
- `mente_canal_janelas` ganha colunas: `views_engajadas`, `minutos`,
  `duracao_media_s`, `curtidas`, `comentarios`, `compartilhamentos`,
  `inscritos_ganhos`, `inscritos_perdidos`.

Duração e formato não ganham tabela nova: `mente_canal_formatos_video` já
guarda as duas colunas e passa a cobrir todo vídeo do catálogo. O formato do
snapshot da execução continua vencendo o dela.

A curva de retenção e a origem do tráfego são **uma por vídeo, da publicação
até o último dia fechado**. Não existem por janela. A retenção na abertura é
portanto uma propriedade do vídeo, e o seletor de período da tela do vídeo não
muda esses dois painéis, que dizem "desde a publicação".

### Coleta

`services/coleta_metricas.py`, sempre em tarefa de fundo:

- Disparada pelo mecanismo `leitura()` com um tipo novo, validade de 1 dia:
  abrir Fluxos ou Vídeos e insights com dado velho agenda a coleta e devolve o
  que já está guardado. O botão de sincronizar e a ferramenta `atualizar_placar`
  também a disparam.
- Por vídeo: uma consulta diária da data de publicação até hoje menos 3 dias.
  Nas coletas seguintes relê a partir de `dias_lidos_ate` menos 3, porque o
  Analytics fecha os dias com atraso. Dia sem linha na resposta conta como zero
  dentro do intervalo lido.
- Retenção e origem do tráfego: uma consulta cada, relidas uma vez por semana
  enquanto o vídeo tem menos de 35 dias, depois ficam como estão.
- Teto por coleta (`FORGE_METRICAS_MAX_VIDEOS_POR_COLETA`, padrão 30) e prazo
  de relógio. Ordem: vídeos de execução primeiro, depois o resto do catálogo,
  do mais novo ao mais antigo. O que ficou de fora entra na próxima.
- Falha de um vídeo deixa só ele pendente. Erro de autenticação, cota ou API
  desativada interrompe a coleta e vira um dos estados que `leitura()` já
  devolve: `reconectar`, `api_desativada` ou `falha_temporaria` (cota esgotada
  cai neste último e tenta de novo depois). As telas já têm texto para os
  três.
- `UNIDADES` e `DIMENSOES` de `services/youtube_analytics.py` ganham as
  métricas e a dimensão novas.
- Duração e formato de todo vídeo do catálogo vêm de `videos.list`, com a cota
  contada como as outras leituras públicas.
- Os números do canal (indicadores e série diária de Vídeos e insights) **não**
  saem da soma das linhas por vídeo: a coleta tem teto de vídeos e inscrito
  ganho fora de uma página de vídeo não aparece por vídeo. Eles continuam
  vindo das consultas de canal em cache por período (`leituras_canal`), que
  ganham as métricas novas.

### Derivados

- **Retenção na abertura:** interpolação linear da curva no ponto
  `segundos / duracao_s`. No longo são 30 s; no Short são 3 s. Fica nula sem
  duração ou sem curva. A proporção pode passar de 1 em Shorts (repetições), e
  é guardada como veio.
- **Janelas D+7 e D+28:** continuam em `mente_canal_janelas`, lidas por
  `atualizar_janelas` com uma consulta de total por janela fechada, como hoje.
  A consulta passa a pedir todas as métricas de uma vez; a tolerância de hoje
  continua: se o Analytics responder 400, repete sem `averageViewDuration` e
  `averageViewPercentage`, e essas duas ficam nulas. Não se soma dia para
  formar janela, porque duração média e percentual assistido são médias e não
  somam. A tabela diária serve às séries e aos períodos livres. Uma janela
  fechada é final e é lida uma vez só; janela já lida sem as colunas novas é
  relida uma vez. Placar, Fluxos e Vídeos e insights leem a janela do mesmo
  lugar, então mostram o mesmo número. `POST experimentos/atualizar` continua
  síncrono com o prazo de 20 s e passa também a agendar a coleta de fundo.
- **Taxas por mil views:** comentários, curtidas e inscritos ganhos por mil
  views da mesma janela, nulas com menos de 100 views na janela.

### Impressões e taxa de cliques

Não existem na API de consultas. O caminho é a Reporting API em lote: criar um
job do relatório `channel_reach_basic_a1` e baixar os arquivos diários. É outro
modo de operar (job, espera, arquivos) e não se sabe quanto histórico ela
devolve. Entra como passo separado no fim do Projeto 4, depois de um teste que
responda: o escopo atual basta, quanto tempo o primeiro relatório leva, quanto
passado vem. O teste cria um job permanente na conta do criador, então só roda
com autorização explícita dele naquele momento. Se o teste falhar, as colunas ficam nulas e vale o campo manual de
`desempenho.json`, que já existe.

## Projeto 5: audiência por fluxo e Vídeos e insights

### Métrica-alvo do fluxo

Cada fluxo declara o que tenta mover:

- Embutidos, em código: `comentarios` mira comentários por mil views;
  `gancho-inicial` mira retenção na abertura; `padrao` não tem alvo.
- Fluxos do criador e da Mente: coluna nova `metrica_alvo` em
  `mente_canal_fluxo_versoes` (migração v20), opcional, de um conjunto fechado:
  `views_d7`, `percentual_assistido`, `retencao_abertura`, `comentarios_mil`,
  `inscritos_mil`.
- A Mente declara o alvo em `criar_fluxo`, que ganha o parâmetro.
- O criador escolhe o alvo no detalhe do fluxo, na tela Fluxos, para qualquer
  versão, inclusive embutida (o valor escolhido vence o do código). A rota
  `PUT /api/canais/{canal}/mente/experimentos/{fluxo}/{versao}/alvo` cria a
  linha em `mente_canal_fluxo_versoes` quando ela não existe (estado
  `experimental`, como uma versão sem linha já é lida hoje) e grava o evento
  `fluxo_alvo_definido`.

A tela Fluxos abre o bloco de público de cada fluxo na métrica-alvo dele.

### Placar

`calcular_placar` passa a carregar, por janela, além de views e percentual
assistido: comentários por mil, curtidas por mil e inscritos por mil. A
retenção na abertura entra uma vez por versão, fora das janelas, porque é uma
por vídeo. Cada métrica vem com amostra, mediana do grupo, mediana do canal no
mesmo formato e razão. As regras não mudam: mediana do canal só com 3 ou mais
vídeos, confiança limitada pela amostra de D+7. `placar_compacto` e
`analise_fluxos` levam os campos novos para a Mente.

### Tela Fluxos, bloco de público

- Seletor de métrica (as seis acima) sobre o mesmo `GraficoFaixa`, sempre com a
  mediana do canal no mesmo formato como referência.
- "Retenção por fluxo" (`GraficoLinha`), só no longo: a curva mediana do fluxo
  escolhido em destaque e a mediana do canal em neutro. Com menos de 3 vídeos,
  as curvas individuais em traço fino no lugar da mediana.

### Vídeos e insights (canal)

- Indicadores com minigráfico e variação contra o período anterior: views,
  minutos, inscritos líquidos, comentários.
- Série diária em `GraficoColunas` com seletor de métrica.
- O catálogo vira `TabelaDados` com as colunas publicação, formato, fluxo,
  views do período, views D+7, percentual assistido, retenção na abertura e
  comentários. A ordenação é do servidor, porque a paginação por cursor
  continua: às três ordens de hoje (data, título, resultado) somam-se views
  D+7, percentual assistido, retenção na abertura e comentários. Formato e
  fluxo são filtros, não ordens.
- O ranking vira `GraficoBarrasOrdenadas`.
- Filtro de formato.

### Vídeo

Conforme a tela-modelo:

- Indicadores: views com a razão contra a mediana do formato, retenção na
  abertura, duração média, minutos, comentários.
- Retenção em `GraficoLinha` com a marca da abertura. Quando o vídeo veio de
  uma execução, as seções do roteiro entram como faixas de fundo rotuladas,
  para ligar a queda ao trecho do roteiro. A fonte é `capitulos` de
  `video/embalagem.json` (`secao`, `inicio_segundos`), que tem um capítulo por
  seção; só entra quando `capitulos_estimados` é falso, ou seja, depois que a
  montagem gravou os tempos reais.
- Views por dia em `GraficoColunas`.
- Origem do tráfego em `GraficoBarrasOrdenadas`, com os nomes das origens em
  português.
- Seletor de período: 7 primeiros dias, 28 primeiros dias, desde a publicação.
- Pauta de origem e medição manual continuam.

### Ferramentas da Mente

`detalhe_video` ganha as métricas novas e a retenção na abertura. Nenhuma
ferramenta nova neste projeto.

## Ordem e entrega

Cinco projetos, cada um com plano próprio, mesclável e utilizável sozinho,
nesta ordem: 1, 2, 3, 4, 5. O 2 e o 3 dependem só do 1. O 5 depende do 1 e do
4.

Cada projeto que toca o banco sobe a versão do esquema, então a produção
precisa ser reiniciada na entrega, e o build do painel roda com a produção
parada.

## Testes e aceite

- **Projeto 1:** teste das funções puras (escala, marcas de eixo, mediana,
  empilhamento, formatos) e de cada componente (desenha os dados, mostra a
  dica no foco, tem a tabela equivalente, estado vazio).
- **Projeto 2:** cada ponto de escrita grava o marco com a chave esperada;
  escrita repetida não duplica; falha de inserção não derruba a ação;
  preenchimento rodado duas vezes dá o mesmo resultado; paginação e filtros da
  rota; agrupamento no painel.
- **Projeto 3:** resumo calculado de uma pasta de execução de exemplo; tempo
  por etapa de uma execução pausada e retomada (soma os dois intervalos);
  normalização das dimensões do revisor com os 13 rótulos reais; resumo
  recalculado quando a execução termina de novo; agregação pura com amostra
  abaixo de 3; rota; tela com os três fluxos; ferramenta da Mente.
- **Projeto 4:** coletor com Analytics falso: primeira leitura, leitura
  incremental, dia ausente como zero, teto e prazo, falha de um vídeo, erro de
  autenticação; derivados (retenção na abertura, janelas, taxas com piso de
  views); janela fechada lida uma vez com todas as métricas e relida quando
  faltam as colunas novas; números do canal vindos da consulta de canal.
- **Projeto 5:** placar com as métricas novas; métrica-alvo; telas com dado
  completo, parcial e ausente.

Aceite visual de cada tela: aberta no painel de verdade, com os dados do canal,
conferida contra a tela-modelo.

## Decisões deixadas para quem constrói

- Onde guardar a marca de "preenchimento do passado já rodou".
- A forma exata dos caminhos SVG e as dimensões internas de cada gráfico.
- O texto exato de `titulo` de cada tipo de marco, seguindo o tom da
  tela-modelo.
- Os nomes em português das origens de tráfego.
- Nome e posição dos ícones das entradas novas da barra lateral.
- Se `producao_runs` e `atividades` sobem na mesma migração quando os projetos
  2 e 3 forem feitos juntos.

## Decisões do autor da spec (o criador não as tomou)

Aprovar esta spec aprova estas decisões; o plano as trata como fechadas.

- Componentes próprios em SVG, sem biblioteca.
- Diário novo com preenchimento do passado.
- Resumo de produção calculado na leitura.
- Uma linha por vídeo e por dia para as séries; janelas fechadas continuam em
  `mente_canal_janelas`, com mais colunas.
- Tempo por etapa reconstruído dos eventos.
- Um número só para o tempo do fluxo (mediana dos totais).
- Conjunto fechado de dimensões do revisor, por normalização, sem mexer no
  revisor.
- Filtros da tela Fluxos valem também para o bloco de público.
- Números do canal continuam vindo de consultas de canal, não da soma por
  vídeo.
- Curva de retenção e origem do tráfego são uma por vídeo, não por janela.
- O criador define a métrica-alvo no detalhe do fluxo.
- `views` como padrão nas comparações, com `views engajadas` ao lado.
- Tela Fluxos nova em Acompanhar, com as decisões mantidas na aba Experimentos.
- Atualização da linha do tempo por consulta a cada 15 s.
- Retenção na abertura em 30 s no longo e 3 s no Short.
- Métrica-alvo por fluxo.
- Seções do roteiro como faixas na curva de retenção.
- Tokens no lugar de custo em dólar.
