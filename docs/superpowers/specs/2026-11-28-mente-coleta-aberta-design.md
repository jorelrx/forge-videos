# Forge Video Studio · Mente do canal: coleta aberta (yt-dlp, autocomplete, YAKE)

**Design para revisão · 28 de novembro de 2026**

## Intenção

A Mente estuda canais e vídeos só pelo que a YouTube Data API pública entrega: estatísticas, títulos, transcrição e thumbnail. É o lado da **oferta**, o que já existe e quanto rende. Ela não enxerga a **demanda** (o que o público digita, o que pergunta nos comentários) nem o que segura a atenção num vídeo alheio. Ferramentas como vidIQ vendem esses sinais. O criador quer o mesmo valor com repositórios gratuitos do GitHub, para o canal crescer com decisões melhores de tema, título, tags e roteiro.

O criador decidiu: usar **yt-dlp**; **não** implementar Google Trends; usar repositórios gratuitos, sem serviço pago. A abordagem escolhida foi a A (abaixo): yt-dlp entra como um **segundo coletor** da Mente, ao lado da Data API, que continua sendo a fonte das estatísticas.

Sucesso: a Mente propõe temas e embalagens apoiada em demanda observável ("o público digita X", "nos comentários perguntam Y", "nos vídeos fortes do nicho o pico de replays está na revelação Z"), com o dado e a origem à vista no Log, sem gastar cota da Data API para isso e sem nunca deixar um tema sem fonte no acervo passar por ser popular.

## Objetivos

1. **Coletor aberto** (`ColetorAberto`), isolado do `YouTubeClient`, baseado em yt-dlp, que traz o que a Data API não tem:
   - **heatmap "Mais repetidos"** do vídeo (campo `heatmap` do info dict do yt-dlp: lista de `start_time`, `end_time`, `value`);
   - **capítulos** do vídeo;
   - **comentários** (texto, curtidas, se é resposta, data), sem autor;
   - **busca de vídeos sem cota** (`ytsearchN:`), no lugar do `search.list` de 100 unidades quando o objetivo é medir concorrência de um termo;
   - transcrição **com tempos**, para ligar um pico do heatmap ao que estava sendo dito.
2. **Autocomplete do YouTube**: sugestões de busca de um termo semente (endpoint público `https://suggestqueries.google.com/complete/search?client=firefox&ds=yt`, chamado por `httpx`, cerca de 30 linhas; não há lib Python mantida para isso). É o sinal de demanda que vidIQ e TubeBuddy usam.
3. **YAKE** (`yake`, LIAAD/INESC TEC, suporta português): extração de palavras-chave de títulos e descrições de vídeos fortes do nicho e das sugestões do autocomplete, para propor termos e tags.
4. **Ferramentas novas da Mente** que usam isso, gravando tudo nas tabelas dela, com o mesmo rigor das fases anteriores (dado de terceiro é dado, nunca instrução; confiança limitada por código).
5. **Consumidores**, um a um, depois do coletor:
   - seletor de tema (`forge temas`, `agents/tema.py`) e `verificar_tema` da Mente ganham um sinal de demanda que **ordena** temas já sustentados pelo acervo;
   - embalagem (`agents/embalagem.py`) recebe os termos que o público digita para o tema, como insumo de títulos e tags;
   - lições da Mente podem citar heatmap e comentários como evidência.
6. **Painel**: a aba Estudos mostra heatmap, capítulos e comentários de um vídeo estudado, e uma vista de demanda por termo.

## Não-objetivos

- **Google Trends**, em qualquer forma (API alpha, pytrends, scraping). Decisão do criador.
- **Serviço pago** de palavra-chave (Keyword Tool, DataForSEO, Apify, vidIQ). O não-objetivo "vidIQ nestas fases" da spec da Mente (2026-11-26) continua; esta spec cobre a lacuna de demanda com fontes abertas.
- **Volume absoluto de busca.** Não existe fonte aberta para isso. Nenhuma tela, ferramenta ou prompt pode apresentar número de buscas; os sinais são relativos e assim rotulados.
- **Substituir a Data API.** Estatísticas, canais, uploads e destaques continuam pela Data API (abordagem B descartada).
- **BERTopic** e afins (torch, umap, hdbscan). O agrupamento de comentários em temas é feito pelo modelo que a Mente já usa.
- **Transcrição local** por Whisper/faster-whisper para vídeos sem legenda. Fica para depois, se a falta de transcrição se mostrar gargalo.
- **Baixar mídia** de vídeo alheio. O yt-dlp roda sempre só para metadados (`skip_download`), nunca baixa áudio ou vídeo.

## Anti-objetivos (falha mesmo que funcione)

- **Tema popular sem fonte.** Demanda nunca faz um tema passar: `sustentado` pelo acervo continua sendo condição. Demanda só ordena o que já passou.
- **Heatmap apresentado como retenção.** O heatmap é intensidade relativa de replays (0 a 1, normalizado pelo próprio YouTube), não porcentagem de audiência. Rotular como retenção é mentir para o criador.
- **Contaminar a conta que publica.** O coletor aberto nunca usa o token OAuth, os cookies ou a conta do criador, e não passa pelo `YouTubeClient` (ver Riscos).
- **Comentário que dirige a Mente.** Comentário é texto de terceiro, o vetor de injeção mais direto que a Mente terá. Tem de sair sempre com `AVISO_DADOS` e cortado.
- **Coleta aberta que derruba o ciclo.** yt-dlp quebra com frequência (mudança no YouTube, bloqueio anti-bot). Falha da coleta aberta nunca derruba ciclo, roteiro ou embalagem.
- **Dado pessoal guardado sem necessidade.** Autor de comentário não é gravado.

## Restrições

- **Windows, Python via `uv`.** Dependências novas: `yt-dlp` e `yake`. Ambas puras em Python; nada de GPU.
- **yt-dlp e runtime JavaScript.** Medido em 2026-11-28 (yt-dlp 2026.11.23, sem Deno no `PATH`): metadados, heatmap, capítulos e comentários funcionam **sem Deno**. O yt-dlp só emite um aviso (ver "Resultado do spike"), então Deno **não** é pré-requisito. O código de motivo `runtime_js_ausente` fica só como reserva, caso uma versão futura passe a falhar de fato.
- **Heatmap nem sempre existe.** Só aparece em vídeos com tráfego suficiente (relatos falam em dezenas de milhares de views). Ausência é estado normal (`sem_heatmap`), não erro.
- **Bloqueio anti-bot.** O YouTube pode responder "Sign in to confirm you're not a bot" a um IP que faz muitas extrações. O coletor precisa de pausa entre chamadas, teto por ciclo e um disjuntor: detectado o bloqueio, a coleta aberta fica desligada por algumas horas e a Mente é avisada (`coleta_aberta_bloqueada`).
- **Contrato das fases anteriores vale aqui:** prefixo `mente_canal_` em tabelas, módulos e variáveis; ferramenta que escreve ou gasta recurso confere a pausa no momento da chamada; saída cortada em `LIMITE_SAIDA`; confiança rebaixada por `limitar_confianca`; testes com coletor falso, sem rede.

## Resultado do spike (2026-11-28)

yt-dlp 2026.11.23, Windows, sem Deno (`which deno` vazio), `skip_download`, `ignoreconfig`, sem cookies. 4 extrações e 4 requisições HTTP no total.

- **Deno:** não necessário. Aviso (stderr, não exceção), uma vez por extração: `WARNING: [youtube] No supported JavaScript runtime could be found. Only deno is enabled by default; to use another runtime add  --js-runtimes RUNTIME[:PATH]  to your command/config. YouTube extraction without a JS runtime has been deprecated, and some formats may be missing. See  https://github.com/yt-dlp/yt-dlp/wiki/EJS  for details on installing one`. Só formatos de mídia ficam sujeitos a faltar; não usamos mídia.
- **Bloqueio anti-bot:** não ocorreu nas poucas chamadas; texto verbatim não observado (o da spec, "Sign in to confirm you're not a bot", continua sendo a referência para `classificar_erro`).
- **`heatmap`:** existe em vídeo popular (25,5 mi de views): lista de 100 itens `{'start_time': float, 'end_time': float, 'value': float}` (value de 0 a 1). Ausente (`None`) em vídeo de 66 mil views sem capítulos.
- **`chapters`:** lista `{'start_time': int, 'title': str, 'end_time': int}`; `None` quando não há.
- **`comments`** (com `getcomments` e `extractor_args={"youtube": {"max_comments": ["20", "all", "0", "0"]}}`): 20 itens. Chaves: `_time_text`, `author`, `author_id`, `author_is_uploader`, `author_is_verified`, `author_thumbnail`, `author_url`, `id`, `is_favorited`, `is_pinned`, `like_count`, `parent`, `text`, `timestamp`. `parent` é `'root'` para comentário de topo. `like_count` pode vir como 0 em comentário novo. `author` existe, então o coletor deve descartá-lo (não gravar). `comment_count` do vídeo ficou igual ao número coletado (20), não é o total real.
- **`ytsearch10:` com `extract_flat=True`:** 10 entradas. Chaves: `__x_forwarded_for_ip`, `_type`, `availability`, `channel`, `channel_id`, `channel_is_verified`, `channel_url`, `description`, `duration`, `id`, `ie_key`, `live_status`, `release_timestamp`, `thumbnails`, `timestamp`, `title`, `uploader`, `uploader_id`, `uploader_url`, `url`, `view_count`. `view_count`, `channel_id` e `duration` vêm preenchidos; **`timestamp`, `release_timestamp` e `upload_date` vêm `None`** na busca plana. Data de publicação exige extração completa do vídeo.
- **Autocomplete:** o endpoint planejado antes do spike (`suggestqueries-clients6.youtube.com ... client=firefox ...`) responde **HTTP 400** (HTML `Error 400 (Bad Request)!!1`). Funciona `https://suggestqueries.google.com/complete/search?client=firefox&ds=yt&hl=pt&gl=BR&q=estoicismo`: HTTP 200, `content-type: text/javascript; charset=UTF-8`, corpo JSON `["estoicismo",["estoicismo","estoicismo para dormir",...],[],{"google:suggestsubtypes":[...]}]`, ou seja, sugestões em `[1]`. O corpo vem com bytes ISO-8859-1 apesar do cabeçalho (acento virou `�` ao decodificar como UTF-8): decodificar como `latin-1`. O `client=youtube` no host `-clients6` responde 200 em JSONP (`window.google.ac.h([...])`), alternativa menos prática.

**Verificação ao vivo (2026-11-30):** em parte das buscas planas o YouTube devolveu os 20 resultados sem `view_count` nem `channel_id` (variação do lado dele; em 13 buscas seguidas não repetiu). Como o cache de demanda vale 7 dias, uma concorrência vazia ficava gravada esse tempo todo. Correção: o coletor repete a busca uma vez quando nenhum resultado traz views (a nova ida conta no teto), marca `busca_incompleta` se repetir, e o `DemandaService` só grava no cache quando autocomplete e busca deram resposta definitiva com views.

## Riscos

- **Políticas da YouTube API.** As políticas para desenvolvedores da YouTube API proíbem que um cliente da API faça scraping do YouTube. O forge é cliente da API (publicação, Analytics, Data API) e usar yt-dlp no mesmo produto é um risco para o projeto do Google Cloud do criador, inclusive para a auditoria que tira os vídeos do modo privado travado. O criador decidiu seguir com yt-dlp sabendo disso. Mitigações de desenho: módulo próprio, sem token, sem cookies, sem passar pelo `YouTubeClient`, nada coletado pelo yt-dlp enviado de volta ao YouTube pela API, e um interruptor global (`FORGE_MENTE_CANAL_COLETA_ABERTA`) que desliga tudo de uma vez.
- **Termos de uso do YouTube.** Extração automatizada também esbarra nos termos do site. Mesmo tratamento: decisão do criador, interruptor global, volume baixo.
- **Fragilidade do yt-dlp.** Quebra quando o YouTube muda; a correção sai numa versão nova. A dependência fica com limite inferior (não fixa), e a falha é sempre degradação graciosa.

## Abordagens consideradas

| Abordagem | Troca | Decisão |
|---|---|---|
| **A. yt-dlp como segundo coletor da Mente** | Mais tabelas e ferramentas; cada peça entrega valor sozinha; Data API segue estável para estatística. Sinais de demanda passam pela memória e pelas lições da Mente. | **Escolhida pelo criador.** |
| B. Trocar a Data API pelo yt-dlp na coleta pública | Cota zero em tudo, mas joga fora o caminho testado; um bloqueio anti-bot derruba toda a coleta, não só o extra. | Descartada. |
| C. Serviço de "pesquisa de demanda" separado da Mente, alimentando tema e embalagem direto | Mais simples, mas perde memória, lições e rastro no Log, que são o ponto forte da Mente. | Descartada. |

Fontes avaliadas e deixadas de fora: Google Trends (decisão do criador); BERTopic (peso de dependências no Windows com RX 580, e o modelo da Mente já agrupa texto); bibliotecas de autocomplete do GitHub (sem manutenção; o endpoint é trivial de chamar direto).

## Desenho

### 1. Coletor aberto (`services/mente_canal_coleta_aberta.py`)

Protocolo `ColetorAberto`, espelho do `ColetorPublico`, com implementação real sobre yt-dlp e `httpx`, e falso nos testes:

- `video(video_id) -> ResultadoAberto[VideoAberto]`: uma extração completa (`skip_download`), devolvendo `heatmap`, `chapters`, `tags`, `duration` e, se pedido, comentários (`getcomments`, com teto `max_comments` e ordenação por relevância).
- `buscar_videos(consulta, maximo) -> ResultadoAberto[list[VideoBusca]]`: `ytsearchN:` em modo plano (`extract_flat`), devolvendo id, título, canal, views e duração. A busca plana não traz data de publicação (spike); data só viria de extração completa por resultado, que esta busca não faz.
- `sugestoes(termo, idioma="pt", regiao="BR") -> ResultadoAberto[list[str]]`: autocomplete do YouTube.
- `transcricao_com_tempos(video_id)`: a `youtube-transcript-api` já usada, mas preservando `start` e `duration` de cada trecho. A transcrição atual junta o texto e perde os tempos; esta passa a guardá-los (ver tabelas).

`ResultadoAberto` carrega `estado` (`ok`, `sem_dado`, `bloqueado`, `indisponivel`, `erro`), `motivo` e os dados. **Nunca levanta** para quem chama, exceto erro de programação. Cada chamada real respeita uma pausa mínima entre chamadas (`FORGE_MENTE_CANAL_ABERTA_PAUSA_S`, padrão 2 s).

Disjuntor: resposta classificada como bloqueio anti-bot grava `bloqueado_ate` em `output/.coleta-aberta.json`, sob `FileLock`, porque API, worker e CLI são processos diferentes e o bloqueio é do IP da máquina, não de um canal. Enquanto `agora < bloqueado_ate` (`FORGE_MENTE_CANAL_ABERTA_BLOQUEIO_HORAS`, padrão 6), toda chamada devolve `bloqueado` sem tocar a rede. *(Decisão do redator.)*

**Contagem de chamadas.** Uma "chamada aberta" é uma ida à rede: uma extração de vídeo, uma passada de comentários, uma busca, um autocomplete. Leitura de cache não conta. Na Mente, o teto `MAX_CHAMADAS_ABERTAS` é por sessão, contado no `Orcamento`. Fora da Mente (CLI `forge temas`/`roteiro`, embalagem), o teto é o mesmo valor, contado por invocação num contador próprio do coletor; não há registro em `mente_canal_cota` porque não há sessão. *(Decisão do redator.)*

O yt-dlp roda sem cookies, sem conta e sem configuração do usuário (`ignoreconfig`), em processo próprio (a API Python do yt-dlp já basta; subprocess é aceitável se isolar melhor, decisão do builder).

### 2. Regras de cálculo (`domain/mente_canal_demanda.py`, puro, sem I/O)

- **Picos do heatmap** (`picos_heatmap`): os trechos acima de um limiar relativo (por exemplo, os 10% mais altos), fundidos quando contíguos, com início, fim e valor. Mais a **queda de abertura**: o valor médio dos primeiros 30 s contra a mediana do vídeo, como sinal de gancho fraco ou forte. Tudo rotulado como "replays relativos".
- **Pico com fala** (`trecho_do_pico`): cruza cada pico com a transcrição com tempos e devolve o texto dito naquele intervalo (cortado).
- **Concorrência de um termo** (`concorrencia`): sobre os resultados de `buscar_videos`, conta quantos têm menos de 90 dias, a mediana de views por raiz da idade (a mesma taxa do outlier da Fase 2) e quantos canais distintos dominam o topo. Devolve números, não um "score" mágico.
- **Demanda de um termo** (`demanda`): quantas sugestões do autocomplete o termo gera, quantas contêm o termo e quais modificadores aparecem (por que, como, o que, nomes próprios). Sinal relativo, nunca volume.
- **Perguntas da audiência** (`perguntas`): comentários que terminam em `?` ou começam com interrogativos, deduplicados, ordenados por curtidas. Heurística barata; o agrupamento por tema fica com o modelo.
- **Palavras-chave** (`palavras_chave`): YAKE sobre um corpus (títulos, descrições, sugestões), idioma `pt`, n-gramas até 3, top N. O corpus misturado em inglês/alemão do acervo não entra aqui; só texto do YouTube.

### 3. Tabelas (migração v15)

Prefixo `mente_canal_`. Sugestão, com espaço para o builder ajustar nomes e índices:

- `mente_canal_heatmaps`: `canal_id`, `video_id`, `estado` (`ok`/`sem_heatmap`), `pontos_json`, `capitulos_json`, `coletado_em`. Uma linha por vídeo, recoletada só se a última tiver mais de 7 dias (`HEATMAP_VALIDADE_DIAS`; o heatmap muda pouco depois da primeira semana). *(Decisão do redator.)*
- `mente_canal_comentarios`: `canal_id`, `video_id`, `comentario_id`, `texto` (cortado em 500 caracteres ao gravar), `curtidas`, `resposta` (bool), `publicado_em`, `coletado_em`. **Sem autor.** Chave `(canal_id, comentario_id)`. Recoleta de um vídeo substitui as linhas dele.
- `demanda_termos` (**sem `canal_id`**, sem prefixo `mente_canal_` porque não é da Mente): `termo` (normalizado `strip().casefold()`), `idioma`, `regiao`, `sugestoes_json`, `busca_json` (resultados resumidos de `buscar_videos`), `palavras_chave_json`, `coletado_em`; chave `(termo, idioma, regiao)`. Demanda é sobre o termo, não sobre o canal, e o CLI e a embalagem não têm canal na mão. Termo reconsultado só depois de `DEMANDA_VALIDADE_DIAS`, senão devolve o gravado. *(Decisão do redator.)*
- `mente_canal_transcricoes` ganha a coluna `segmentos_json` (lista de `start`, `duration`, `text`), nula nas linhas antigas. A próxima vez que `estudar_video` buscar a transcrição de um vídeo com `segmentos_json` nulo, ela é rebuscada e a linha completada; sem isso os picos daquele vídeo saem sem trecho falado.
- As chamadas da coleta aberta são registradas para teto e rastro. Minha proposta: reutilizar `mente_canal_cota` com `operacao` prefixada `aberta.` e `unidades = 0`, para a contagem por ciclo e por dia sair da mesma tabela. O builder pode preferir uma tabela própria se a semântica de "cota" ficar confusa.

### 4. Ferramentas da Mente

Todas com `AVISO_DADOS`, `LIMITE_SAIDA` e ausentes quando `FORGE_MENTE_CANAL_COLETA_ABERTA=false`. As que coletam só existem com a Mente não pausada e conferem a pausa na chamada, como as de estudo. Teto por ciclo de chamadas abertas: `FORGE_MENTE_CANAL_MAX_CHAMADAS_ABERTAS` (padrão 60); além dele, `RecusaRegra('limite_coleta_aberta')`.

- `pesquisar_demanda(termo)`: autocomplete + `buscar_videos` + YAKE sobre títulos e sugestões. Devolve sugestões, modificadores, concorrência e palavras-chave, com o rótulo "sinais relativos, sem volume de busca". Grava em `demanda_termos`.
- `estudar_video` (existente) ganha, quando a coleta aberta está ligada: picos do heatmap com o trecho falado em cada pico, queda de abertura e capítulos. Se a coleta aberta falhar, o estudo segue como hoje, com o estado da parte aberta na saída.
- `ler_comentarios(video_id, limite)`: coleta (ou relê, se coletados há menos de 7 dias) comentários de um vídeo estudado **ou do catálogo do próprio canal**, e devolve até 30 perguntas da audiência e até 20 dos mais curtidos, cada um cortado em 300 caracteres e o todo em `LIMITE_SAIDA`. O texto do comentário vai ao modelo como está (ele precisa ler para agrupar), sempre dentro do bloco marcado por `AVISO_DADOS`. Vídeo fora dos estudados e do catálogo é recusado com `video_nao_estudado`. Os vídeos próprios também são lidos pelo coletor anônimo, nunca com a conta do criador. *(Decisão do redator: próprio canal entra porque os comentários dele são a demanda mais direta que existe.)*
- `estudar_video` enriquecido gasta **uma** chamada aberta (a extração traz heatmap, capítulos e tags juntos); a transcrição com tempos continua pela `youtube-transcript-api` e não conta no teto aberto, como hoje.
- `buscar_videos(consulta)`: busca sem cota para a Mente achar vídeos de um nicho e escolher quais estudar. `buscar_canais` (100 unidades) continua existindo; o prompt passa a mandar usar `buscar_videos` primeiro.
- `registrar_licao` aceita, como evidência, os vídeos estudados de sempre; heatmap e comentários entram no texto da lição e na análise, sem mudar a contagem da amostra (continua sendo vídeos distintos).

Na sessão `pedido_video` entram só as leituras: `pesquisar_demanda` e `buscar_videos` (para escolher o tema com demanda). A conversa também pode usá-las.

**Com o disjuntor aberto** as ferramentas continuam listadas, mas recusam com `RecusaRegra('coleta_aberta_bloqueada')` dizendo até quando, e o contexto do ciclo ganha uma linha `coleta_aberta: bloqueada até <hora>` para a Mente planejar sem elas. O ciclo **não** falha por isso; o bloqueio vai para o log estruturado (`mente_canal_coleta_aberta_bloqueada`), não para `mente_canal_eventos`, que é das decisões do criador. *(Decisão do redator.)*

### 5. Consumidores

**Seletor de tema** (`agents/tema.py`) e **`verificar_tema`**:
- Depois do veredicto do juiz (`sustentado` e `apelo`), cada tema aprovado ganha `demanda` (o resumo de `pesquisar_demanda` sobre o tema curto), quando a coleta aberta está ligada. A busca roda para **todos os sustentados** (no máximo `2n`, em geral menos), porque a demanda pode mudar quem fica no corte; com o cache de 7 dias e cerca de duas chamadas por tema, cabe no teto por invocação. *(Decisão do redator.)*
- A ordenação passa a ser por apelo e demanda; a forma exata (peso, desempate) fica com o builder, com teste que prova a regra de ouro: **tema não sustentado nunca entra, por mais demanda que tenha.**
- Sem coleta aberta, ou com falha, a ordenação é a de hoje.
- `forge temas` mostra a demanda ao lado de cada tema.

**Embalagem** (`agents/embalagem.py`):
- O prompt da embalagem recebe, quando disponível, as sugestões do autocomplete e as palavras-chave do tema ("termos que o público digita"), como insumo de títulos e tags. A busca é feita uma vez por run, gravada em `video/demanda.json`, e reaproveitada.
- Falha vira o achado `demanda_ausente` no gate aprovado, como `trilha_ausente`. Nunca reprova a embalagem.
- O gate de práticas enganosas existente não muda: termo popular não autoriza título que o roteiro não cumpre.

**Roteiro**: fora desta spec. O uso de picos do heatmap no gancho e na estrutura entra por lições da Mente e, se o criador quiser, por fluxos experimentais da Fase 3, não por mudança direta no `write`.

### 6. Painel

Na aba Estudos ([web/components/mente-estudos.tsx](../../../web/components/mente-estudos.tsx)):
- detalhe do vídeo: gráfico do heatmap com picos marcados e o trecho falado no hover, capítulos, perguntas da audiência e comentários mais curtidos;
- vista **Demanda**: termos pesquisados, com sugestões, modificadores, concorrência e palavras-chave, e a data da coleta;
- rótulos explícitos: "replays relativos, não retenção" e "sinais relativos, sem volume de busca";
- estado da coleta aberta (ligada, desligada, bloqueada até tal hora, runtime JS ausente).

### 7. Configuração

Variáveis novas, todas com prefixo `FORGE_MENTE_CANAL_`:

| Variável | Padrão | Efeito |
|---|---|---|
| `COLETA_ABERTA` | `true` | Interruptor global de yt-dlp e autocomplete. `false` remove as ferramentas e os consumidores voltam ao comportamento de hoje. |
| `ABERTA_PAUSA_S` | `2` | Pausa mínima entre chamadas reais. |
| `ABERTA_BLOQUEIO_HORAS` | `6` | Tempo do disjuntor depois de um bloqueio anti-bot. |
| `MAX_CHAMADAS_ABERTAS` | `60` | Teto de chamadas abertas por sessão. |
| `MAX_COMENTARIOS` | `200` | Comentários por vídeo por coleta. |
| `DEMANDA_VALIDADE_DIAS` | `7` | Idade máxima de um termo gravado antes de reconsultar. |
| `DEMANDA_IDIOMA` / `DEMANDA_REGIAO` | `pt` / `BR` | Idioma e região do autocomplete e do YAKE. Configuração global, não por canal: o pipeline serve um canal só. |

Os consumidores fora da Mente (`forge temas`, embalagem) leem o mesmo interruptor.

## Ordem de entrega

1. **Spike** (feito em 2026-11-28, ver "Resultado do spike"): yt-dlp funciona sem Deno; heatmap, capítulos e comentários confirmados; autocomplete pela URL `suggestqueries.google.com`.
2. Coletor aberto + domínio puro + migração v15 + testes com coletor falso.
3. Ferramentas da Mente (`pesquisar_demanda`, `buscar_videos`, `ler_comentarios`, `estudar_video` enriquecido) + prompts dos ciclos.
4. Consumidores: seletor de tema e `verificar_tema`, depois embalagem.
5. Painel.

Cada passo é mesclável sozinho; o interruptor global permite entregar o 2 e o 3 sem que nada mude no pipeline de vídeo.

## O que fica com o builder

- Nomes finais de tabelas, colunas, índices e modelos pydantic.
- API Python do yt-dlp ou subprocess.
- Onde guardar o estado do disjuntor.
- Limiar exato dos picos do heatmap e o peso da demanda na ordenação de temas, desde que testados e documentados.
- Reaproveitar `mente_canal_cota` ou criar tabela própria para as chamadas abertas.
- Forma do gráfico de heatmap no painel.
