# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

**CreatorBrain / forge-videos** — a LangGraph pipeline that generates Portuguese video scripts (roteiros) for the YouTube channel **Conquistas Cósmicas**. From a theme (or none — it picks one the acervo can support), it researches the acervo, plans a thesis, writes a 9-section long-form script, iterates with a reviewer agent until approved, and emits the publishing package (titles, thumbnail concept, description, chapters, tags).

> Note: `README.md` describes an older module layout (`writer/`, `orchestrator/`, `llm/`, `output/`). The current tree is `agents/`, `orchestration/`, `llms/`, `services/`, `prompts/`. Trust the code, not the README, for structure.

## Commands

```bash
uv sync                                  # core deps

uv run forge temas --n 5                 # themes the acervo supports, ranked by appeal
uv run forge roteiro                     # theme picked by the selector (top suggestion)
uv run forge roteiro --tema "..."        # fixed theme
uv run forge roteiro --provider lm-studio
uv run forge roteiro --retomar output/runs/<ts>-<slug>   # resume a prior run from disk
uv run forge auth youtube login          # one-time Google login for publishing
uv run forge publicar output/runs/<id> --titulo 1 [--agendar 2026-11-21T18:00-03:00]

uv run pytest                            # full suite (model mocked, no network)
uv run pytest -k research                # one module
uv run pytest tests/agents/test_write.py::test_name   # single test
```

`roteiro` prints the output path to stdout and per-node progress (`[tema]`, `[research]`, ...) plus the run dir to stderr. Config comes from `FORGE_`-prefixed env vars / `.env` (see `infrastructure/config.py`). Minimum to run anthropic: `FORGE_ANTHROPIC_API_KEY`.

## Architecture

### The graph ([orchestration/graph.py](src/forge/orchestration/graph.py))

A LangGraph `StateGraph` over shared `RoteiroState` (a `TypedDict`, [orchestration/state.py](src/forge/orchestration/state.py)):

```
tema → research → plan → write → review → (conditional)
```

`rotear()` decides after each review:
- `review.verificar` non-empty → **research** (fact-check handoff: reviewer flagged claims needing verification)
- `review.aprovado` → END
- else, under `max_review_rounds` → **write** (revise using review notes)
- `passos >= max_passos` → END (hard budget cap on total steps, independent of the review-round cap)

`write` can *also* jump straight back to research via `Command(goto="research")` when the model sets `falta_pesquisa` — the material doesn't support a section. So research is re-entered from two places, and it merges directed follow-up briefs into the accumulated `research_notes` rather than replacing them.

**Two counters, two limits:** `rounds` counts review iterations (`max_review_rounds`, default 8); `passos` counts every node execution (`max_passos`, default 20) and is the backstop against runaway loops.

`plan` also classifies the theme into one of the channel's four `eixo`s (or none); the value rides in the state, in the plan artifact's frontmatter, and through `--retomar`.

`write` makes **one model call per section**, not one for the whole script: asked for ~2,000 words at once the model shortens the text and the word-for-word check between `conteudo` and `blocos` fails more often. Each call gets the section's role, word target and the sections already written. On a revision round only the sections named in the reviewer's notes (`Nota.secao`) are rewritten; the rest pass through untouched. That targeted path requires a previous script with all nine sections **and the same thesis** — after a research loop the plan is redone and everything is rewritten. A note without a valid section name is a general note and also rewrites everything, never silently dropped.

### Agent contract ([agents/](src/forge/agents/))

Each stage module (`tema`, `research`, `plan`, `write`, `review`) exports:
- `LE` — the list of state keys the agent reads. `com_wrapper` in graph.py narrows the full state down to `LE` before calling the node, so agents can't accidentally depend on unlisted state.
- a pure function doing the LLM work.

`com_wrapper` also writes the stage's artifact to disk and increments `passos`. A node returning a dict with `_raw` gets that written as a `.raw.md` sidecar (unparsed model output).

### Run artifacts & resume ([services/artefatos.py](src/forge/services/artefatos.py))

Every stage writes a numbered markdown file (`00-tema.md`, `01-research.md`, `03-write-r1.md`, ...) into `output/runs/<ts>-<slug>/`. `--retomar` reconstructs `RoteiroState` by parsing these back and returns the first pending stage. Subtleties encoded here (with comments explaining why): write/review files are numbered by counting existing files, not by `rounds`; `-r10` sorts after `-r2` by parsed round number, not lexically; section parsing is restricted to the closed set `SECOES_NOMES` so a stray `##` in prose can't create a phantom section. The final approved script is rendered separately by [services/storage.py](src/forge/services/storage.py) into `output/roteiros/`.

### Providers ([llms/model.py](src/forge/llms/model.py), [infrastructure/config.py](src/forge/infrastructure/config.py))

Providers: `anthropic` (API key), `openai`, `lm-studio`, `codex` (ChatGPT subscription) and `claude` (Claude subscription). `settings.resolved_model` / `settings.resolved_api_key` pick model + key for the *active* provider. Keys never cross providers — a missing key fails with an explicit `API key ausente para o provider '<name>'` instead of an opaque 401 downstream.

`claude` ([services/claude_cli.py](src/forge/services/claude_cli.py), [llms/claude.py](src/forge/llms/claude.py)) only goes through the official `claude -p`: the subscription OAuth token must not be used outside Anthropic's tools. Each call runs with `--safe-mode --strict-mcp-config --tools ""` in an empty dir under `%TEMP%/forge-claude/` — outside the repo on purpose, since the CLI walks up looking for CLAUDE.md — so the user's CLAUDE.md, hooks, plugins and MCP never reach the script prompt. A lone user message goes raw (not JSON), an empty system prompt becomes a neutral one, the system prompt goes by file (Windows command-line limit), and every `*_API_KEY` plus the parent session's `CLAUDECODE`/`CLAUDE_CODE_*` markers are stripped so billing stays on the subscription. A truncated structured answer raises `llm_output_truncated` at once: the CLI ignores `max_tokens`, so the budget-doubling retry would only repeat the call. `review_provider='lm-studio'` is rejected (the broker only manages the main provider's VRAM). Errors are decided by `is_error`, never `subtype` (an auth failure arrives as `subtype: "success"`). `claude auth status` can say `loggedIn` with a dead refresh, so the preflight makes one real minimal call (`ClaudeCLI.sondar`); the dashboard health probe only reads `auth status`, to not spend quota on every poll. Fix an expired session with `claude auth login` in a terminal.

`FORGE_REVIEW_PROVIDER` (+ optional `FORGE_REVIEW_MODEL`) runs the `review` node on a different provider than the writer (`build_review_model`, `build_graph(..., revisor=)`); a model reviewing its own text tends to approve it. Equal to `provider` or empty = one model. `FORGE_MODEL` belongs to the writer and never leaks to the reviewer. A pesquisa não depende mais do provider: todo provider passa pelo mesmo caminho, o acervo. O que varia entre providers é só o modelo e a chave.

### Prompts & skills

- **Prompts** ([prompts/](src/forge/prompts/)) are markdown loaded by name via `load_prompt()`. Editing a prompt needs no Python change.
- **Skills** ([skills/](src/forge/skills/)) are markdown with frontmatter (`nome`, `dono`, `dominio`) and sections `Critérios` / `Anti-padrões` / `Procedimento`. `load_skills()` injects them into prompts. Key rule: the **`Procedimento` section is only shown to the owning agent** (`dono`) — it's the boundary between what a *producer* agent sees and what a *reviewer* must not. An unrecognized section title raises rather than passing silently.

### Canal: Conquistas Cósmicas

The pipeline serves one channel; there is no multi-channel abstraction. Identity enters through the existing markdown mechanisms:

- [skills/canal.md](src/forge/skills/canal.md) — voice (second person, calm, no hype), soft CTA only in Espelho and Fecho. Loaded by `plan`, `write` and `review`.
- `skills/conquistas-cosmicas/references/<eixo>.md` — one reference per editorial axis (`EIXOS` in [skills/loader.py](src/forge/skills/loader.py)), loaded by `carregar_eixo`. It guides writing and lists common false attributions; it is **not** evidence — only an acervo passage is. `SKILL.md` and `scripts/` in that folder are the original manual flow and are not read by the pipeline.
- [domain/roteiro.py](src/forge/domain/roteiro.py) — section word targets sum to 1,600–2,450 (11–16 min at 150 wpm). [services/qualidade_roteiro.py](src/forge/services/qualidade_roteiro.py) adds retention gates: total under 1,500 words and a Gancho opening with a greeting or "neste vídeo" are blocking; a subscribe/like request outside Fecho is a warning.

**Theme selector** ([agents/tema.py](src/forge/agents/tema.py)): the model proposes candidates framed by viewer pain, code runs each candidate's queries against the acervo, and a second call judges — with the excerpts in hand — which are truly supported and how appealing they are. A candidate needs a `sustentado` verdict and at least `research_min_sources` passages. No supported candidate raises `SemTemaSustentado`; a theme is never invented. Axes with no surviving candidate are reported as uncovered — that is the cue to ingest books in the `research` project.

**Citations** ([services/citacoes.py](src/forge/services/citacoes.py)): the acervo's books are in English and German, the narration in Portuguese. `CitacaoLiteral.traducao` lets a block quote its own translation: `trecho` (original) must be in the passage, `traducao` must be in the spoken text, and the narration announces it as a free translation. `video/citacoes.json` is derived by code from the structured blocks plus passages — no model call — with type `literal`, `traducao` or `parafrase`.

**Packaging** ([agents/embalagem.py](src/forge/agents/embalagem.py)): only for an approved script, with the model still resident. One model call proposes titles, thumbnail text and prompt, description opening, chapter labels and tags; code assembles what is fact — chapter times (estimated from word count until real audio durations exist), sources from `citacoes.json`, and the pinned comment (Espelho's closing question). [services/qualidade_embalagem.py](src/forge/services/qualidade_embalagem.py) enforces YouTube's limits; a rejected package gets one retry with the findings in the prompt. In the CLI a failed package never fails the command. In the Studio it runs inside the `plano_midia` stage, **before** the media plan, so a rejected title does not cost the beat calls; rejection fails the stage with `packaging_gate_failed`. Outputs: `video/embalagem.json` and `embalagem.md`. The montage later replaces the estimated chapter times with real ones (`aplicar_tempos_reais`).

### Acervo ([services/acervo.py](src/forge/services/acervo.py))

A pesquisa não usa a web. Um serviço externo, `acervo`
(`FORGE_ACERVO_URL`, default `http://127.0.0.1:8000`), indexa livros de domínio
público e devolve passagens com caminho canônico estável (`PassageOut.path`) —
é esse caminho que o roteiro cita. O forge só consome: ingestão de livros é do
acervo (`POST /books/{book_id}/ingest`), não daqui.

Acervo fora do ar levanta `AcervoIndisponivel`. Não existe fallback para busca
web: um fallback silencioso reintroduziria exatamente a fonte não-citável que
este desenho elimina.

Depois da busca, um juiz de relevância (`FORGE_JUIZ_RELEVANCIA`, ligado por
padrão) decide quais passagens realmente respondem — busca semântica devolve
pontuação alta para material fora de assunto. Ele julga contra as queries e,
no handoff `review → research`, contra o `pedido` dirigido; não contra o tema
nu. Uma chamada por pesquisa, com o pool fundido: a atribuição de lacuna por
query é aproximada por isso, e `_julgar_e_registrar` diz onde.

O juiz é opcional e o roteiro não é. Chamada que estoura mantém todas as
passagens e não registra lacuna nenhuma; um veredicto que reprova um pool de
uma dúzia ou mais inteiro é lido como juiz quebrado, não como lacuna
(`POOL_MINIMO_PARA_DESCONFIAR_DO_JUIZ`) — sem esse piso, um veredicto ruim
produzia roteiro sem fonte alguma.

Os dois arquivos de realimentação ([services/lacunas.py](src/forge/services/lacunas.py))
não recebem os mesmos casos. `unanswered_questions.txt` é do acervo (só a
pergunta, deduplicada — aquele projeto lê o arquivo de volta), e só recebe a
rejeição do juiz, que é a única lacuna que o acervo não detecta sozinho: a
busca que não casa com nada ele já registra ele mesmo. A evidência completa de
todos os casos vai para `respostas_ruins.jsonl` ao lado. O append à pergunta
vai sob `FileLock` — no Windows o modo `a` não é atômico entre processos — e
nenhuma das duas escritas pode derrubar o roteiro.

### Vídeo: broker, plano de mídia e manifesto

`forge roteiro` grava, além do roteiro, `<run>/video/midia.json` — os blocos de
narração com tags de controle do TTS e um prompt de imagem por beat visual. É o
último artefato que exige LLM.

Os blocos de narração são cortados por código
([narracao/fatiar.py](src/forge/narracao/fatiar.py)), não pelo modelo: fatiar é
operação determinística, e pedi-la a um LLM custou, uma vez, 85 palavras de um
roteiro de 1079. A rubrica de cena entre parênteses e a ênfase markdown são
retiradas — nenhuma das duas é narração. `_conferir_cobertura` recusa o plano
cujos blocos não reproduzam o roteiro palavra por palavra.

O modelo é chamado uma vez por seção e só para propor os beats de imagem,
recebendo os blocos já prontos e a rubrica do autor como semente visual.

[gpu/broker.py](src/forge/gpu/broker.py) mantém **um** consumidor de GPU
residente por vez (`llm`, `tts`, `imagem`), com lock de arquivo em
`output/.gpu.lock`. A troca acontece por fase, nunca por item. Os liberadores
reais estão em [gpu/liberadores.py](src/forge/gpu/liberadores.py) e confirmam a
VRAM de volta antes de devolver o slot.

**TTS** ([executors/audio.py](src/forge/executors/audio.py),
[executors/audiocpp_server.py](src/forge/executors/audiocpp_server.py)): a etapa
de áudio sobe um `audiocpp_server` residente (o Higgs carrega uma vez, ~8 s na
RX 580) e faz um pedido HTTP por trecho, com as sementes `tts_seed`, 1042, 2042.
Trecho que esgota as sementes na GPU vai para uma thread de CPU com servidor
próprio, em paralelo — a GPU segue nos trechos seguintes; só a thread principal
emite eventos. Queda ou OOM do servidor reinicia o processo uma vez por
backend; erro 500 genérico falha o trecho na hora. Armadilha do contrato:
`voice_ref`/`reference_text` vão no nível de cima do JSON — dentro de `options`
o servidor os ignora e devolve 200 com voz não clonada; cada subida faz uma
sonda que exige 500 para um `voice_ref` inexistente. Os PIDs ficam em
`output/.tts-servidor.json`, e `liberar_tts` encerra o servidor órfão (só se a
linha de comando ainda for `audiocpp_server`).

[services/manifesto.py](src/forge/services/manifesto.py) dá estado próprio a cada
bloco e cada beat; [services/runner.py](src/forge/services/runner.py) consome os
pendentes agrupados por tipo, tomando o slot uma vez por grupo e regravando o
manifesto depois de cada item. Os executores de áudio e imagem entram por
injeção.

### Acabamento do vídeo (montagem e imagens)

Nenhuma etapa nova no Studio: a montagem e as imagens ganharam o acabamento, e
nada disso chama modelo. [services/linha_tempo.py](src/forge/services/linha_tempo.py)
dá o início e o fim reais de cada bloco a partir dos WAVs; cartões, legenda e
capítulos leem dela, para nunca discordarem do áudio.

- **Crossfade** ([executors/ffmpeg.py](src/forge/executors/ffmpeg.py),
  `crossfade_videos`): cada clipe leva `crossfade_segundos` a mais (menos o
  último) e um passe único encadeia `xfade` com offset na duração nominal
  acumulada — a linha do tempo fica igual à da narração. Preto só na abertura e
  no fim. O grafo vai em arquivo (`-/filter_complex`) por causa do limite de
  linha de comando do Windows.
- **Trilha** ([services/trilha.py](src/forge/services/trilha.py)): faixa de
  `FORGE_TRILHAS_DIR` (subpasta do eixo tem preferência), escolhida pelo hash do
  id da run. `mix_audio` normaliza a voz a −14 LUFS e abaixa a trilha sob ela
  (`sidechaincompress`). `<faixa>.txt` vira `Música: ...` na descrição. O
  pipeline não baixa nem gera música: licença é do usuário. `narration.wav`
  continua sendo a voz pura — a validação mede nela.
- **Cartões de fonte** ([services/cartoes.py](src/forge/services/cartoes.py)):
  `video/cartoes.ass`, queimado no passe de crossfade. Só aparece o que
  `citacoes.json` resolve; caminho sem entrada não gera cartão. Paráfrase vira
  rodapé quando a obra muda ou na primeira citação da seção; literal/tradução
  até 220 caracteres ocupa a tela.
- **Legenda** ([services/legendas.py](src/forge/services/legendas.py)):
  `video/legendas.srt`, por frase, tempo repartido por caracteres dentro do
  bloco. Não é queimada. É a única peça do acabamento que reprova a montagem.
- **Thumbnail** ([services/thumbnail.py](src/forge/services/thumbnail.py)): a
  etapa de imagens gera a base pelo provider e desenha o texto por código
  (Pillow) em `video/thumbnail.jpg`, 1280×720, abaixo de 2 MB. Não é item do
  plano: falha vira o aviso `thumbnail_ausente`.

Trilha, cartões, thumbnail e capítulos reais nunca derrubam a etapa: viram
achados num gate aprovado (`trilha_ausente`, `cartoes_ausentes`,
`capitulos_estimados`). A aba Publicação do painel
([web/components/publication.tsx](web/components/publication.tsx)) lê esses
artefatos; `GET /artifacts/{id}/content?download=1` responde com
`Content-Disposition`, porque painel e API ficam em portas diferentes.

### Publicação no YouTube ([services/publicacao.py](src/forge/services/publicacao.py))

`forge publicar <run>` ou o botão da aba Publicação sobem uma run aprovada
pela YouTube Data API ([services/youtube.py](src/forge/services/youtube.py),
httpx puro) com o login OAuth
([services/youtube_auth.py](src/forge/services/youtube_auth.py), PKCE em
loopback com o cliente OAuth desktop do próprio usuário). O Google fixa o canal
na tela de login, então há um token por canal
([services/youtube_canais.py](src/forge/services/youtube_canais.py),
`FORGE_YOUTUBE_CANAIS_DIR`); o painel envia o JSON do cliente e dispara o login
pela API (`/api/youtube`, callback em loopback numa thread da API — painel e
API na mesma máquina). A retomada usa o canal gravado no estado. Sempre privado
ou agendado. `video/publicacao.json` é o estado: a retomada reusa a sessão de
upload retomável e nunca sobe um segundo vídeo; thumbnail e legenda recusadas
viram aviso. No painel o envio roda numa thread da API (`Publicador`), fora do
worker e da máquina de estados — a run já terminou. Projeto do Google Cloud sem
auditoria deixa o vídeo travado em privado: limite do Google, não do código.

### Shorts ([domain/formato.py](src/forge/domain/formato.py))

O mesmo pipeline produz um YouTube Short vertical, de até 3 minutos, escolhido na criação da run (controle Longo/Short do formulário do painel; a CLI `forge roteiro` continua só longa). Tudo que difere entre os formatos mora num `PerfilFormato`, com dois exemplares, `PERFIL_LONGO` e `PERFIL_SHORT`. O formato vem de `config_snapshot["formato"]`; sem o campo a run é longa, e um valor desconhecido falha com `ValueError` em vez de virar longo em silêncio. `RunSnapshot.perfil` resolve o perfil, e `PerfilFormato.aplicar(settings)` é a identidade no longo (`sobrescreve_settings`): um override do operador continua valendo.

A regra que segura o desenho: nenhum executor, agente ou gate testa `formato == "short"`. Todos leem campos do perfil (dimensões, arquitetura, limites de palavras, `thumbnail`, `capitulos`, `legenda_queimada`, `enviar_srt`...). A única exceção é o código que só tem o artefato em mãos: `conferir_embalagem` e `publicacao.py` decidem por `Embalagem.formato`, dado gravado no `embalagem.json`. Um formato novo entra como mais um perfil, sem `if` espalhado.

O roteiro do Short tem três seções, Gancho, Nucleo e Fecho, e o gate bloqueia total fora de 100–175 palavras e menção ao vídeo longo (`referencia_longo`). Tem prompts próprios (`*_short.md`) e skills próprias (`story_short`, `retention_short`, `canal_short`), trocadas por `PerfilFormato.skills`. A imagem é 576x1024 (mesma contagem de pixels de 1024x576, que cabe na VRAM da RX 580), o vídeo é 1080x1920 e a legenda é queimada ([services/legenda_short.py](src/forge/services/legenda_short.py)); o cartão de fonte fica no topo da tela vertical. O Short não tem thumbnail, capítulos, comentário fixado nem `.srt` enviado ao YouTube. A validação final reprova Short acima de 180 s e avisa acima de 75 s. A revisão editorial segue opcional no Short do zero, mas sem prévia da abertura: `plano_midia` só a renderiza com `perfil.thumbnail`, e a direção de thumbnail da proposta vira direção visual da primeira imagem. Os fluxos de geração foram escritos para as nove seções do longo; `instrucoes_do_fluxo` ([domain/fluxo_geracao.py](src/forge/domain/fluxo_geracao.py)) dá ao Short texto próprio para os fluxos embutidos e um aviso de adaptação na frente de um fluxo personalizado, e devolve o texto como está no longo. Esses textos (e o pedido de recortes em `agents/editorial.py`) ficam em tabelas indexadas pelo nome do formato: formato ausente da tabela recebe o texto do longo.

O aceite ponta a ponta (`test_run_short_ponta_a_ponta`, em [tests/services/test_executors_acceptance.py](tests/services/test_executors_acceptance.py)) percorre as oito etapas reais sob o worker real, com modelo, acervo, TTS, ComfyUI, ffmpeg e ffprobe falsos.

**Short derivado** ([services/shorts.py](src/forge/services/shorts.py), [api/routes/shorts.py](src/forge/api/routes/shorts.py)): de uma run longa `completed` saem até 5 propostas de Short (`PropostaShort`: gancho, ideia, trecho literal do roteiro, fontes). O modelo propõe e o código valida (`validar_propostas`): trecho que não está no roteiro ou fonte fora da pesquisa da run é descartado com motivo. A geração roda numa `BackgroundTask` da API, fora da fila e do worker; só um lote `gerando` por run (segundo pedido: 409 `lote_em_andamento`), e um lote preso vira `falhou` na subida da API. Aprovar uma proposta cria uma run `formato: short` com `origem_run_id`, `origem_tema`, `proposta_short` e o `fluxo_geracao` da longa no snapshot; é a presença de `proposta_short` que marca o derivado (`RunSnapshot.proposta_short`), e aprovar de novo devolve a mesma run. O lote guarda o `sha256` de `video/roteiro.json`: se o roteiro mudou, ele aparece `desatualizado` e suas propostas pendentes dão 409 `lote_desatualizado`. A pesquisa do derivado copia a da origem, com as fontes da proposta na frente, e nunca chama o acervo (origem sumida falha com `origem_indisponivel`, classe `USER`); buscas dirigidas durante o roteiro seguem como no longo. A ponte para o vídeo completo só é aceita no Fecho (`permite_referencia_longo_no_fecho`); no resto do Short continua bloqueada. `test_short_derivado_ponta_a_ponta` cobre o caminho da API de lotes ao `completed`.

**Publicação do Short derivado** ([services/publicacao.py](src/forge/services/publicacao.py), [services/origem_short.py](src/forge/services/origem_short.py), [services/agenda_shorts.py](src/forge/services/agenda_shorts.py)): a presença de `video/origem.json` marca o derivado; Short do zero e vídeo longo publicam como sempre. O derivado só sobe quando o `video_id` do longo é conhecido, pela publicação do longo pelo forge (`publicacao.json` da origem, que vence) ou pelo link informado à mão (`PUT /api/runs/{id}/shorts/longo`, aceita URL de qualquer formato ou o ID de 11 caracteres, gravado em `video/longo-manual.json`); sem ele, `OrdemDoShortRecusada` (422). A situação do longo vem da API do YouTube no momento do pedido (`situacao_video`), não do que o forge gravou: longo `public` aceita qualquer data; `private` com `publishAt` exige `publicar_em` igual ou depois dela; `private` sem data ou `unlisted` só aceita Short privado e sem data. A conferência roda fora da trava do `Publicador`, e a retomada de um upload já iniciado não a repete. A descrição ganha no fim `Vídeo completo: {título do longo} — https://youtu.be/{id}`, com o título vindo da API. `GET /publication` devolve o bloco `short` com a data sugerida (sempre há uma: 2 dias depois do último entre agora, o longo e os irmãos com envio agendado; o horário do longo só se mantém quando respeita os 2 dias; o painel não bloqueia Agendar, a conferência real no YouTube decide) e o checklist com a URL do Studio do Short. O vínculo de vídeo relacionado é passo manual no Studio: a Data API não o expõe. `test_short_derivado_publica_depois_do_longo` ([tests/api/test_publication.py](tests/api/test_publication.py)) cobre recusa em D−1, envio em D+2 e checklist.

### Mente do canal, Fase 1 ([services/mente_canal.py](src/forge/services/mente_canal.py), [agents/mente_canal.py](src/forge/agents/mente_canal.py))

Um agente por canal que lê os dados do YouTube e do próprio forge, escreve notas e relatórios e responde ao criador. A Fase 1 é só a base: ler, lembrar, relatar e conversar. Na Fase 1 ela não produz nem publica nada; gerar e agendar vídeo veio na Fase 4. A spec está em [docs/superpowers/specs/2026-11-26-mente-do-canal-design.md](docs/superpowers/specs/2026-11-26-mente-do-canal-design.md). Os estudos (Fase 2), os experimentos (Fase 3) e o plano e execução (Fase 4) estão nas seções seguintes.

O prefixo é `mente_canal` (tabelas `mente_canal_*`, módulos, variáveis) porque a branch `feat/mente-fase-4`, ainda não mesclada, é dona de `mente_*` para o caminho de pesquisa. Sem o prefixo as duas colidiriam no merge.

- **Modelo próprio** ([llms/mente_canal.py](src/forge/llms/mente_canal.py), `FORGE_MENTE_CANAL_PROVIDER`/`_MODEL`): provider, modelo e chave não vêm do escritor nem do revisor, para que trocar um não mexa na outra. Padrão `claude` (assinatura, sem chave) com `claude-sonnet-5-5`; `anthropic` usa o mesmo modelo por chave; `openai` exige `FORGE_MENTE_CANAL_MODEL` explícito, e chave ausente falha com mensagem clara. No `claude` ([llms/mente_canal_claude.py](src/forge/llms/mente_canal_claude.py)) o `claude -p` segue sem ferramentas próprias (`--tools=`), como no roteiro: as ferramentas da Mente vão descritas no prompt de sistema e o modelo responde por `--json-schema` com `texto` + `chamadas` (`ferramenta`, `argumentos_json` em texto, porque cada ferramenta tem schema próprio); o adaptador converte em `tool_calls`, e argumento que não vira objeto entra como `invalid_tool_calls`. Lista vazia encerra. A entrada conta os tokens de cache (no CLI quase todo o contexto chega como cache), e o custo em US$ é referência pela tabela de preços da API: na assinatura o limite real é a cota, cujo esgotamento fecha a sessão como `erro_modelo`. No Anthropic o raciocínio é `between_tools` (pensa entre chamadas de ferramenta, sem pensamento estendido longo, que só encareceria o ciclo) e há fallback de servidor para recusa (`BETA_FALLBACK`), então uma recusa não derruba o ciclo.
- **Nasce desligada**: nada chama o modelo até alguém ativar o canal (`POST /ativar`). Gasto de API só acontece por decisão explícita.
- **Dono = quem ativou**. Ciclo agendado não tem usuário na frente, então usa a credencial do dono gravada na ativação (`leitores_reais(db, settings, canal, dono)`); sem acesso do dono ao canal o contexto falha em vez de ler com outra identidade.
- **Uma sessão `em_andamento` por canal**: garantido pelo índice único parcial `idx_mente_canal_uma_ativa` no SQLite, não por um `if` — duas threads ou processos não furam. Segunda tentativa vira `MenteOcupada` (409). Sessão que ficou `em_andamento` por queda do processo não pode travar o canal para sempre: `liberar_sessoes_orfas` as marca `falhou` com `erro_codigo='interrompida'` na subida da API (`create_app`). Uma sessão fechada por fora nunca é reescrita: `fechar_sessao` só fecha `em_andamento` (senão registra e devolve `False`), `executar_sessao` recusa sem chamar o modelo uma sessão que não esteja `em_andamento` naquele canal, e o loop confere a própria sessão antes de cada chamada e ferramenta — varrida no meio, para como `falhou`/`interrompida`. Sem isso, um `concluida` atrasado apagaria a liberação e o canal teria duas sessões gastando o mesmo teto.
- **Orçamento** ([services/mente_canal_execucao.py](src/forge/services/mente_canal_execucao.py)): limite por ciclo (`FORGE_MENTE_CANAL_MAX_FERRAMENTAS`, `_MAX_TOKENS`, `_MAX_CUSTO_CICLO_USD`) e por dia (`_MAX_CUSTO_DIA_USD`, descontado do gasto já registrado). `Orcamento.esgotado()` é consultado antes de **cada** chamada ao modelo e de cada ferramenta, não só no início, porque um loop de ferramentas estoura o custo no meio. O gasto do dia vem de `mente_canal_gastos`: uma linha por chamada de modelo, gravada no loop na hora, somada pelo `criado_em` no dia local (faixa UTC). Não é o total da sessão (que fica só para exibição) porque uma conversa reaberta hoje começou ontem e uma sessão que caiu nunca fechou. Preço: `FORGE_MENTE_CANAL_PRECO_ENTRADA_USD_MTOK`/`_SAIDA_USD_MTOK` (os dois ou nenhum) vencem a tabela `PRECOS_USD_POR_MTOK`; modelo sem preço é recusado no preparo (`ValueError`, 409 `configuracao`; o agendador registra e pula), porque sem preço o teto de custo não teria efeito. Custo `None` no `Orcamento` ficou só como defesa.
- **Agendador** ([services/agenda_mente_canal.py](src/forge/services/agenda_mente_canal.py)): thread daemon ligada pela fábrica `criar_app` de [api/__main__.py](src/forge/api/__main__.py) (o uvicorn a chama com `factory=True`), **depois** de `create_app`, e **não** dentro dele — `create_app` roda em testes e em reloads e subiria agendadores duplicados. A ordem importa: ligado antes, o primeiro tick abria sessão que a varredura de órfãs de `create_app` marcava `interrompida`, e numa base nova achava as tabelas da v11 ainda inexistentes. Um ciclo diário por canal a partir de `FORGE_MENTE_CANAL_HORA_CICLO` no `FORGE_MENTE_CANAL_FUSO`; `FORGE_MENTE_CANAL_AGENDADOR=false` desliga. Dia perdido (API fora) não é recuperado: no máximo um ciclo por dia local, para a volta da máquina não gastar um ciclo atrasado sem ninguém olhando. O dia é marcado **antes** de preparar o ciclo, então uma falha não se repete a cada minuto no mesmo dia.
- **Confiança limitada por código** ([domain/mente_canal.py](src/forge/domain/mente_canal.py), `limitar_confianca`): o modelo declara a confiança de cada achado, mas o código a rebaixa pelo tamanho da amostra (`AMOSTRA_MINIMA_MEDIA`, `AMOSTRA_MINIMA_ALTA`). Poucos vídeos não sustentam "alta", e quem decide isso não pode ser o modelo que quer parecer convincente.
- **Ferramentas** ([services/mente_canal_ferramentas.py](src/forge/services/mente_canal_ferramentas.py)): todas de leitura (resumo do canal, vídeos, execuções, publicações, fluxos, Board), mais `gravar_nota` e `emitir_relatorio`, que só escrevem na memória da própria Mente. Na Fase 1 não havia ferramenta que publicasse, agendasse, editasse ou gastasse fila; a Fase 4 trouxe `gerar_video`, `agendar_publicacao` e afins, sob os limites e a fila de decisões descritos na seção da Fase 4. Toda ferramenta que escreve ou gasta cota (`ESCRITA` em `mente_canal_ferramentas.py`) confere a pausa **no momento da chamada**, não só na montagem: pausar no meio de uma conversa recusa a ferramenta com `mente_pausada`. Texto vindo do YouTube (títulos, descrições, comentários) é dado, nunca instrução: o prompt de sistema ([prompts/mente_canal_sistema.md](src/forge/prompts/mente_canal_sistema.md)) manda tratá-lo como conteúdo a analisar, porque um comentário é texto de terceiros; o título do canal (de `acesso_canais` para o dono, senão o id) fecha esse prompt como bloco JSON, sem nome de canal fixo. A saída de cada ferramenta é cortada em `LIMITE_SAIDA`. Chamada que o provider não conseguiu ler (`invalid_tool_calls`) vira passo `erro`/`argumentos_invalidos`, volta ao modelo como `ToolMessage` e conta no orçamento de ferramentas.
- **Log**: tabelas `mente_canal_sessoes`, `_mensagens`, `_passos` (cada chamada de ferramenta, com entrada, saída e duração), `_eventos` (sem `CHECK` em `acao`: as fases seguintes gravam decisões do criador ali; valida o tipo `AcaoEvento`), `_notas`, `_relatorios` e `_gastos` ([repositories/mente_canal.py](src/forge/repositories/mente_canal.py)). Tudo que o agente fez fica reconstruível pela aba Log.
- **API** ([api/routes/mente_canal.py](src/forge/api/routes/mente_canal.py), `/api/canais/{canal}/mente`): estado, `ativar`, `pausar`, `retomar`, `ciclos` (manual), `conversas` e `conversas/{sessao}` (pergunta e continuação), `sessoes`, `sessoes/{id}`, `eventos`. Ciclo e conversa respondem 202 e rodam fora da requisição. Com o agendador desligado o estado traz `proximo_ciclo` nulo: não promete ciclo que não vai rodar.
- **Painel**: página `web/app/canais/[canal]/mente` ([page.tsx](web/app/canais/[canal]/mente/page.tsx)) com três abas — Visão geral (estado, próximo ciclo, relatório e notas), Log (sessões, mensagens e passos) e Perguntar à Mente (conversa).

### Mente do canal, Fase 2: Estudos ([services/mente_canal_estudos.py](src/forge/services/mente_canal_estudos.py), [services/mente_canal_coleta.py](src/forge/services/mente_canal_coleta.py))

A Mente estuda outros canais e vídeos, grava análises e lições, e as relê nos ciclos. Plano: [docs/superpowers/plans/2026-11-26-mente-fase2-estudos.md](docs/superpowers/plans/2026-11-26-mente-fase2-estudos.md). Tudo é dado público da Data API: retenção, tempo de exibição e taxa de cliques de vídeo alheio não existem, e nenhuma tabela, ferramenta ou tela finge tê-los.

- **Tabelas** (migração v12 em [repositories/migrations.py](src/forge/repositories/migrations.py), acesso por [repositories/mente_canal_estudos.py](src/forge/repositories/mente_canal_estudos.py)): `mente_canal_referencias` (estado `lista`/`sugerido`/`descartado`; origem `criador`/`destaque`/`busca`/`estudo`), `_canais_estudados`, `_videos_estudados`, `_retratos`, `_transcricoes`, `_analises`, `_licoes` e `_cota`. A v12 também acrescenta a coluna `detalhe` a `mente_canal_eventos`: as decisões do criador sobre referências (`referencia_adicionada`, `_aceita`, `_descartada`, `_removida`) entram ali com o id do canal de referência.
- **Coletor** ([services/mente_canal_coleta.py](src/forge/services/mente_canal_coleta.py)): protocolo `ColetorPublico` (canal por id ou handle, nome e handle de vários canais em lote, uploads, `videos.list`, canais em destaque, busca, transcrição, thumbnail) sobre o `YouTubeClient`; a implementação real é `coletor_real` e os testes injetam um falso. Cada chamada devolve `Coleta` com dados, unidades gastas e operações (`CUSTO_COTA`: `search` 100; `channels`, `playlistItems`, `videos` e `channelSections` 1; `videos.list` e o `channels.list` em lote com até 50 ids). O handle é gravado sem o `@` (`customUrl` vem com ele); o painel põe o prefixo. Transcrição (`youtube-transcript-api`, idiomas `pt`, `pt-BR`, `en`, `de`, `es`) e thumbnail nunca derrubam quem chama: falha vira `sem_transcricao` com o motivo, ou `False`. A thumbnail só baixa de `https` em `i.ytimg.com`/`i9.ytimg.com`, exige `content-type` de imagem e grava por arquivo temporário + `os.replace`.
- **Cota**: `EstudosMente._gastar` é o único caminho de cota. Toda unidade de chamada bem-sucedida vai para `mente_canal_cota` (por operação, com a sessão ou nula) e para `Orcamento.registrar_cota` quando há sessão, **inclusive a resolução de canal que o criador faz na página** (sessão nula, mesmo quando o canal não é encontrado: a chamada já custou). Chamada que falha depois das tentativas (rede, 5xx, 401, cota do YouTube) levanta antes de `_gastar` e não é contada. Tetos: `FORGE_MENTE_CANAL_MAX_COTA_CICLO` (1500 unidades por sessão, no `Orcamento`) e `FORGE_MENTE_CANAL_MAX_BUSCAS_DIA` (3 buscas por canal e dia local, somadas de `mente_canal_cota`; excedido vira `RecusaRegra('cota_busca_esgotada')`). A busca por tema é o último recurso: o canal em destaque custa 1 unidade, a busca 100.
- **Regras de cálculo** ([domain/mente_canal_estudos.py](src/forge/domain/mente_canal_estudos.py), puro, sem I/O): formato `short` até 180 s, senão `longo` (a Data API não diz o formato; um longo de menos de 3 minutos sai como short, erro aceito). Vídeo sem duração interpretável é pulado (`mente_canal_video_ignorado`), porque sem ela não há formato. Outlier = `views / sqrt(max(1, idade em dias))` dividido pela mediana dessa taxa entre os vídeos coletados do canal **do mesmo formato**: longo se compara com longo e Short com Short, senão todo Short de um canal de longos viraria outlier só pela escala. `None` no formato com menos de 3 vídeos com views (canal com 2 Shorts fica sem pontuação nos Shorts). Mediana de views do canal: a dos longos quando há 3 ou mais longos com views, senão a de todos; dentro desse conjunto, vídeos com 7+ dias, ou todos quando há menos de 3 desses. Frequência: média de dias entre as até 20 publicações mais recentes; `None` com menos de 2. Vídeo sem `publicado_em` fica fora desses cálculos. A referência aceita @handle, id `UC…` ou URL do YouTube (`interpretar_referencia`); o resto é `referencia_invalida`.
- **Retratos**: o vídeo só ganha novo retrato (views, curtidas, comentários) enquanto tem menos de 30 dias, no máximo um a cada 20 h. Depois disso o último retrato fica como está.
- **Reescrita sem perda**: `salvar_video` mantém outlier, thumbnail e estado da transcrição já gravados quando o vídeo é salvo de novo sem eles (`_CAMPOS_PRESERVADOS`), então recoletar estatísticas não apaga o que um `estudar_video` anterior baixou. Vídeo novo nasce com `transcricao_estado='pendente'`.
- **Ferramentas** ([services/mente_canal_ferramentas.py](src/forge/services/mente_canal_ferramentas.py)): `estudar_canal`, `buscar_canais`, `estudar_video` e `registrar_licao` da spec, mais `registrar_analise` (a spec não dizia onde gravar a análise por vídeo) e as leituras sem cota `listar_referencias` e `listar_estudos`. `estudar_video` só aceita id de vídeo de 11 caracteres (`^[A-Za-z0-9_-]{11}$`); textos de análise e lição são aparados, e texto só com espaços é recusado. Texto do YouTube é dado: toda ferramenta que o devolve leva `AVISO_DADOS` e a saída segue cortada em `LIMITE_SAIDA`. Mente pausada não recebe ferramenta que escreva nem que gaste cota, e `registrar_licao` não existe em sessão `conversa`: a resposta livre do chat não grava lição. `estudar_video` guarda a thumbnail em `<FORGE_MENTE_CANAL_ESTUDOS_DIR>/<canal>/thumbs/<video_id>.jpg` (padrão `data/mente_canal`) e a transcrição; o trecho que volta ao modelo é limitado a 6000 caracteres. A thumbnail vai ao painel, não ao modelo (o `claude -p` roda sem ferramentas, só texto), então `elementos_thumbnail` da análise é opcional.
- **Lição**: precisa citar vídeos já estudados (senão `video_nao_estudado`). A amostra é o número de vídeos de origem distintos, contado pelo código, nunca informado pelo modelo; a confiança declarada é rebaixada por `limitar_confianca` (menos de 3 = `baixa`; 3 a 5 = no máximo `media`; `alta` com 6 ou mais).
- **Sugestões**: `estudar_canal` registra como `sugerido` os canais em destaque ainda fora da tabela (`origem='destaque'`, `origem_detalhe` = id do canal estudado) e o próprio canal estudado quando ainda não estava (`origem='estudo'`). Os destaques novos ganham título e handle numa chamada `channels.list` em lote (`YouTubeClient.canais_publicos`, 1 unidade por até 50 ids, contada como as outras e feita só quando há destaque novo): sem isso a sugestão chegava como `UC…` cru, irreconhecível antes de Aceitar; `buscar_canais` registra os resultados (`origem='busca'`). Canal já na tabela (lista, sugerido ou descartado) nunca é reescrito, então um descarte do criador vale. Só o criador promove a `lista`, pela página.
- **Ciclo semanal** ([agenda_mente_canal.py](src/forge/services/agenda_mente_canal.py), `tipo_do_ciclo`; prompt em [prompts/mente_canal_ciclo_semanal.md](src/forge/prompts/mente_canal_ciclo_semanal.md)): no dia `FORGE_MENTE_CANAL_DIA_CICLO_SEMANAL` (padrão 6, domingo, `date.weekday()`) o ciclo das 06:00 é `ciclo_semanal` **no lugar** do diário, não além dele; segue um ciclo por dia, com a mesma marca `ultimo_ciclo_diario`. O contexto traz notas, até 20 lições e as referências em `lista`. O prompt de sistema diz que esse bloco JSON é dado, não instrução (títulos de canais e lições derivam de texto de terceiros). O semanal manda estudar a lista (nunca estudados ou há mais de 7 dias), descobrir canais pelos destaques antes da busca, estudar outliers, revisar lições, olhar o próprio canal e emitir o relatório exatamente uma vez.
- **API** ([api/routes/mente_canal_estudos.py](src/forge/api/routes/mente_canal_estudos.py), `/api/canais/{canal}/mente`, toda rota sob `exigir_canal`): `referencias` (GET, POST, `{ref}/aceitar`, `{ref}/descartar`, DELETE), `estudos/canais`, `estudos/videos` (filtros `ref`, `formato`, `outlier_min`, `com_licao`, `desde`, `ordem`, `limite`), `estudos/videos/{id}` (vídeo, retratos, análise, lições, transcrição), `estudos/videos/{id}/thumbnail` e `estudos/licoes`. Só `POST referencias` gasta cota (1 unidade por `channels.list`) e exige credencial do canal com escopo de leitura do YouTube (`ContextoCanal.pode_ler`; sem ela, 409 `reconectar`). Token revogado ou expirado (`YouTubeAuthError`/`YouTubeSessaoExpirada`) também vira 409 `reconectar`, e cota do YouTube esgotada (`YouTubeQuotaError`) vira 429 `cota_youtube`; nos três casos nada é gravado. Aceitar, descartar ou remover referência inexistente é 404 sem evento. A rota da thumbnail monta o caminho a partir do id validado (`^[A-Za-z0-9_-]{1,64}$`) e da pasta de estudos, nunca da coluna `thumbnail_arquivo`, que pode vir de outro diretório de trabalho.
- **Painel** ([web/components/mente-estudos.tsx](web/components/mente-estudos.tsx)): aba Estudos da página da Mente, com a lista de referências (adicionar, aceitar ou descartar sugeridos, remover) e as vistas Canais, Vídeos (retratos, análise, transcrição, thumbnail) e Lições. Todo canal (lista, sugeridos, estudados) linka para `https://www.youtube.com/channel/<id>`, e o destaque mostra o nome do canal de origem quando conhecido. A thumbnail vem da rota da API e, sem arquivo baixado, cai para `thumbnail_url` (CDN do YouTube). A análise sai em campos rotulados (Abertura, Estrutura, Padrão de título, Elementos da thumbnail, Por que funcionou). O estado vazio só aparece sem canais, vídeos e lições: `estudar_video` avulso cria vídeo sem canal estudado. Retrato com views ocultas fica fora da curva.

### Mente do canal, Fase 3: Experimentos ([services/mente_canal_experimentos.py](src/forge/services/mente_canal_experimentos.py), [domain/mente_canal_experimentos.py](src/forge/domain/mente_canal_experimentos.py))

A Mente propõe fluxos de geração de roteiro como experimentos e o painel compara os vídeos de cada versão contra a mediana do canal. Plano: [docs/superpowers/plans/2026-11-27-mente-fase3-experimentos.md](docs/superpowers/plans/2026-11-27-mente-fase3-experimentos.md). A Mente cria; quem aprova ou rebaixa é sempre o criador. Nada impede um fluxo experimental de ser usado: é o criador quem decide rodá-lo. A geração e a publicação pela Mente vieram na Fase 4 (seção seguinte), e a publicação só aceita fluxo aprovado, salvo decisão do criador sobre aquele vídeo.

- **Versão = hash** ([domain/fluxo_geracao.py](src/forge/domain/fluxo_geracao.py), `versao_fluxo`): 12 hex do sha256 das instruções sem as bordas em branco. `FluxoGeracao.versao` é `@property`, não campo: os snapshots das runs são validados com `extra="forbid"` e `model_dump` não pode ganhar uma chave nova. Fluxo personalizado já é imutável, então cada id tem uma versão; um fluxo embutido cujo texto mude no código ganha versão nova, e a antiga segue no placar pelas runs que a usaram. Run sem `fluxo_geracao` no snapshot é o fluxo `padrao`; snapshot malformado vira log (`mente_canal_run_ilegivel`) e a run é pulada, nunca quebra a leitura.
- **Tabelas** (migração v13 em [repositories/migrations.py](src/forge/repositories/migrations.py), acesso por [repositories/mente_canal_experimentos.py](src/forge/repositories/mente_canal_experimentos.py)): `mente_canal_fluxo_versoes` (estado `experimental`/`aprovado`/`rebaixado`, origem `embutido`/`criador`/`mente`, raciocínio, lições, fluxo base, quem e quando decidiu, motivo), `mente_canal_janelas` (views e % assistido das janelas de 7 e 28 dias, origem `analytics` ou `manual`) e `mente_canal_formatos_video` (duração e formato de cada vídeo do catálogo). Versão sem linha na tabela é lida como `experimental` com a origem padrão (embutido ou criador).
- **Transições** (`proximo_estado`): `aprovar` vale para `experimental` e `rebaixado`; `rebaixar` vale para `experimental` e `aprovado` (descartar um experimento é rebaixá-lo) e exige motivo de 1 a 500 caracteres; o motivo de aprovar é opcional. Qualquer outra combinação é `TransicaoInvalida`. A transição é conferida na mesma transação `immediate` que grava o estado e o evento `fluxo_aprovado`/`fluxo_rebaixado` (com a `conta` e o `detalhe` `{fluxo_id, versao, motivo}`), então duas abas decidindo ao mesmo tempo não furam: a segunda vê o estado novo e recebe a recusa. O estado ainda não filtra nada no formulário de vídeo nem no Board: os fluxos da Mente aparecem lá como qualquer fluxo do canal, é assim que o criador roda o experimento.
- **Janelas** (`atualizar_janelas`): D+7 e D+28 contam do dia de publicação no fuso do Analytics (`America/Los_Angeles`). Uma janela só é lida quando `fim < hoje − 3 dias` (`ATRASO_ANALYTICS_DIAS`). Não se exige o dia a dia completo porque o Analytics omite dias sem views: exigir todos os dias deixava vídeo de pouco tráfego pendente para sempre. O total da janela é final, e linha de views ausente vale 0; são duas consultas de total por janela (views e `averageViewPercentage`, esta tolerando 400). Medição manual (`video/desempenho.json`) entra com `origem='manual'` só quando não há linha `analytics`; o Analytics sobrescreve o manual, nunca o contrário. Na amostra de uma versão e nas medições manuais só entram runs com `publicacao.json` concluído, com `video_id` e `canal_id` igual ao do canal ou nulo; run sem vídeo publicado conta em `runs` da versão mas fica fora da amostra. A mediana de base do canal lê todo vídeo do catálogo com janela lida, tenha run ou não.
- **Limites por chamada**: no máximo `FORGE_MENTE_CANAL_MAX_JANELAS_ATUALIZACAO` (20) janelas por atualização, da publicação mais antiga para a mais nova, e a resposta diz quantas ficaram `pendentes`. `prazo_s` é um prazo de relógio contado desde o começo da chamada (catálogo, formatos e leituras): a rota do painel passa `FORGE_MENTE_CANAL_PRAZO_ATUALIZACAO_S` (20 s) para ficar abaixo dos 30 s do proxy do Next (sem isso o painel recebia 500 sem corpo); vencido o prazo, os lotes de formato restantes são pulados (esses vídeos ficam sem formato até a próxima chamada) e nenhuma janela nova é lida. A ferramenta da Mente não tem prazo. Ordem de leitura: janelas de vídeos ligados a qualquer run (com `video_id` publicado) primeiro, depois o resto do catálogo, do mais antigo ao mais novo. Falha de um vídeo (`YouTubeError`, rede, dado ilegível) deixa só aquela janela pendente e não trava as mais novas; erro de auth, sessão, cota ou API desativada propaga. O formato de vídeos sem run vem de `videos.list` (1 unidade por até 50 ids, contada em `mente_canal_cota` e no `Orcamento` da sessão); vídeo de run usa o formato do snapshot, que vence a tabela.
- **Placar** (`calcular_placar`, puro): uma entrada por (fluxo, versão, formato), porque o Short derivado copia o fluxo do longo e a mediana de um formato nunca pode ser comparada com a do outro. Para D+7 e D+28: amostra, mediana de views do grupo, mediana do canal **no mesmo formato** (`None` com menos de `AMOSTRA_MINIMA_CANAL` = 3 vídeos com a janela lida), razão entre as duas e mediana do % assistido. `confianca_maxima` é `limitar_confianca("alta", amostra D+7)`: o teto vem da amostra, calculado por código, não do que o modelo diz.
- **Ferramentas** ([services/mente_canal_ferramentas.py](src/forge/services/mente_canal_ferramentas.py)): `placar_experimentos` (leitura, sem cota; devolve `placar_compacto()`: por versão estado, origem, base, lições, contagem de runs e de runs com vídeo e, por formato, confiança e D+7/D+28 com amostra, mediana, mediana do canal, razão e % assistido; sem instruções, raciocínio nem listas de runs, que `listar_fluxos` e o painel dão. O resumo do contexto do ciclo usa o mesmo helper, `compactar_versao`), `atualizar_placar` (gasta cota; oferecida com a Mente ativa e o leitor de Analytics presente; sem conexão ou escopo recusa com `reconectar`/`sem_autorizacao` antes de chamar o YouTube) e `criar_fluxo`. Mente pausada fica só com `placar_experimentos`. Nenhuma ferramenta aprova, rebaixa ou edita: `criar_fluxo` nasce `experimental` e recusa com `licao_desconhecida`, `fluxo_desconhecido`, `fluxo_duplicado` (mesma versão de um fluxo do canal), `nome_duplicado` (mesmo nome de um fluxo do canal, sem diferenciar caixa nem bordas em branco) ou `limite_experimentos` (já há `FORGE_MENTE_CANAL_MAX_FLUXOS_EXPERIMENTAIS`, padrão 3, versões da Mente abertas; sem o teto a lista de fluxos do Board encheria). Não há trava para esse limite porque só uma sessão `em_andamento` por canal pode criar fluxo. O contexto do ciclo ganha um resumo dos experimentos e os rebaixamentos recentes, para a Mente não repropor o que o criador descartou.
- **Lição aplicada**: `criar_fluxo` grava em `aplicacoes_json` de cada lição citada `{"tipo": "fluxo", "fluxo_id", "versao", "sessao_id", "em"}`, a ponte "estudei, apliquei" da spec, e a aba Estudos mostra "Aplicada em".
- **API** ([api/routes/mente_canal_experimentos.py](src/forge/api/routes/mente_canal_experimentos.py), `/api/canais/{canal}/mente`, sob `exigir_canal`): `GET experimentos` (versões com placar, runs e `atualizado_em`), `POST experimentos/atualizar`, `POST experimentos/{fluxo}/{versao}/aprovar` e `/rebaixar`. Atualizar exige credencial com escopos de leitura e Analytics (senão 409 `reconectar`, também para token revogado) e dá 429 `cota_youtube` na cota esgotada. Decisão: 404 `versao_nao_encontrada`, 409 `transicao_invalida`; motivo vazio no rebaixamento ou acima de 500 caracteres é recusado primeiro pela validação do pydantic (422 genérico de validação), e o 422 `motivo_invalido` da rota fica só como defesa da regra do serviço.
- **Painel** ([web/components/mente-experimentos.tsx](web/components/mente-experimentos.tsx)): aba Experimentos, com as versões agrupadas por fluxo, o placar por formato (D+7 e D+28, razão, amostra e confiança), as runs, Aprovar, Rebaixar (pede o motivo) e "Atualizar números". Falha de rede ou corpo que não é JSON vira mensagem legível com o código HTTP.
- **Promoção e Board**: a proposta de promoção entra na fila de decisões e o placar aparece na Visão geral (Fase 4); o estado do fluxo aparece no Board e no formulário de vídeo, sem bloquear nada para o criador.

### Mente do canal, Fase 4: Plano e execução ([services/mente_canal_plano.py](src/forge/services/mente_canal_plano.py), [domain/mente_canal_plano.py](src/forge/domain/mente_canal_plano.py))

A Mente gera vídeos, pede e aprova Shorts derivados, agenda publicações e propõe promoções, tudo dentro de limites semanais e sob a fila de decisões do criador. Plano: [docs/superpowers/plans/2026-11-27-mente-fase4-plano-execucao.md](docs/superpowers/plans/2026-11-27-mente-fase4-plano-execucao.md). A Mente nunca promove, rebaixa, edita instruções de fluxo, escreve em `skills/` ou `prompts/`, cancela agendamento nem toca a GPU: geração é uma run na fila como qualquer outra (`ControlPlaneService.enfileirar`), e as ações do criador (promover, cancelar, decidir) ficam na página.

- **Tabelas** (migração v14 em [repositories/migrations.py](src/forge/repositories/migrations.py), acesso por [repositories/mente_canal_plano.py](src/forge/repositories/mente_canal_plano.py), `PlanoRepository`): `mente_canal_decisoes` (tipo `video`/`promocao`/`run_reprovada`; estado `pendente`/`aprovada`/`recusada`/`dispensada`; motivo, quem e quando decidiu, `detalhe_json`) e `mente_canal_publicacoes` (uma linha por run agendada pela Mente, com `publicar_em`; é daqui que sai a contagem do limite de publicações). A v14 também reconstrói `aprovacoes_pauta` com as colunas `origem` (`criador`/`mente`) e `mente_sessao_id`: a unicidade `(conta, canal, revisao)` virou o índice parcial `idx_aprovacoes_pauta_revisao` (`WHERE origem='criador'`), o que exige recriar a tabela. Dois índices únicos parciais seguram a idempotência: `idx_mente_canal_decisoes_run` (uma decisão por canal, tipo e run) e `idx_mente_canal_decisoes_promocao` (uma promoção pendente por fluxo e versão). `criar_decisao` usa `INSERT OR IGNORE` e devolve a existente com `False`, então sincronização repetida ou concorrente não duplica.
- **Marca da Mente**: `config_snapshot["mente_canal"] = {"sessao_id": ...}` (`MARCA_MENTE`). Run sem a marca é do criador: a Mente não a agenda (`run_de_outro_autor`) e ela não entra na fila nem na contagem de gerações. `workflow_version` e `git_commit` das runs vêm de `ApiServices` (a rota passa; o agendador recebe de `criar_app`).
- **`gerar_video` não mexe no rascunho do Board**: não usa `BoardRepository.aprovar` (que substituiria o rascunho e perderia o que o criador edita). `aprovar_pela_mente` ([repositories/board_criativo.py](src/forge/repositories/board_criativo.py)) grava direto em `aprovacoes_pauta` com `origem='mente'`, `revisao=0`, `conta_id` = dono e a sessão, e cria a run na mesma transação `immediate` (confere antes o acesso do dono ao canal; sem ele, `sem_acesso`). O episódio aparece no Board pela lista de aprovações já existente. Só vídeo longo; Short sai por `gerar_shorts_derivados` e `aprovar_short` (o caminho de lotes de [services/shorts.py](src/forge/services/shorts.py), com `extra_snapshot` levando a marca). Sem `revisao_editorial` no snapshot. As lições citadas ganham `aplicacoes_json` `{"tipo": "video", "run_id", ...}`.
- **Limites semanais** (`FORGE_MENTE_CANAL_MAX_GERACOES_SEMANA`, padrão 3; `FORGE_MENTE_CANAL_MAX_PUBLICACOES_SEMANA`, padrão 3; antecedência `FORGE_MENTE_CANAL_ANTECEDENCIA_HORAS`, padrão 12). Gerações: runs marcadas do canal criadas nos últimos 7 dias, Shorts incluídos; a conferência roda **dentro da transação que cria a run** (`_conferir_limite(conn)`, também passada como `antes_de_criar` ao aprovar Short), então duas chamadas simultâneas não passam do teto. Publicações: `cabe_no_limite_semanal` ([domain/mente_canal_plano.py](src/forge/domain/mente_canal_plano.py)) olha por `publicar_em`, não pelo momento do pedido: nenhuma janela de 7 dias pode ter mais datas que o limite, mesmo com pedidos em dias diferentes. Um agendamento cancelado (`agendamento_cancelado_em` no `publicacao.json`) deixa de contar. A conferência e o envio ficam sob `_TRAVA_AGENDA`, para a contagem e o registro em `mente_canal_publicacoes` não serem furados por duas threads. Recusas: `limite_semanal_geracoes`, `limite_semanal_publicacoes`.
- **Fila sincronizada por código** (`sincronizar_decisoes`): cria, de forma idempotente, `run_reprovada` para run da Mente `failed` e `video` para run da Mente `completed` cujo fluxo (id e versão) não está `aprovado` e que ainda não iniciou publicação. Roda no início de cada sessão (falha vira log `mente_canal_sincronizacao_falhou` e a sessão segue), no `GET decisoes` e dentro de `agendar_publicacao`. Run da Mente que falha nunca é publicada.
- **Regra de publicação** (`agendar_publicacao`, na ordem em que recusa): `run_de_outro_autor`, `run_nao_concluida`, `antecedencia_minima` (`publicar_em` com fuso, a no mínimo a antecedência configurada de agora; sem fuso falha na validação de `AgendarPublicacao`), `recusada_pelo_criador` (decisão `video` recusada, com o motivo), `requer_aprovacao` (fluxo não `aprovado` e sem decisão `video` aprovada; o estado é lido na hora, então um fluxo rebaixado depois de gerar também é recusado), `ja_publicado`, `publicacao_em_andamento`, `limite_semanal_publicacoes`, `publicacao_recusada`, `titulo_invalido`, `ordem_do_short` (de `OrdemDoShortRecusada`: Short derivado só depois do `video_id` do longo), `reconectar`, `cota_youtube`, `youtube_erro`. Publicação é sempre agendada, nunca `public` imediato. **Upload já iniciado é recusado** (`publicacao_em_andamento`: qualquer `publicacao.json` que não esteja em `falhou`, mesmo antes de existir `upload_uri`), não retomado com data nova: o criador o retoma na aba Publicação. A decisão `video` aprovada só registra a autorização; a Mente agenda no próximo ciclo (ou o criador publica pela aba Publicação). Recusa com motivo vai para `recusas_recentes` no contexto dos ciclos, para a Mente não insistir.
- **Promoção pela fila** (`propor_promocao`): cria a decisão `promocao` com o placar compacto preenchido pelo código, nunca pelo modelo; recusa `fluxo_desconhecido`, `ja_aprovado`, `sem_amostra` (nenhum vídeo da versão com D+7 lido) e `proposta_pendente`. Aprovar a decisão (`resolver_decisao`) **confere antes que a versão ainda existe** (senão `KeyError`, 409 `versao_inexistente` na rota) e só então resolve e chama `ExperimentosMente.decidir("aprovar")` com a conta do criador; versão já aprovada por outro caminho (`TransicaoInvalida`) vira log, não erro.
- **Decisões** (`resolver`, puro): `video` e `promocao` aceitam `aprovar` e `recusar`; `run_reprovada` só `dispensar`; decisão já resolvida é `DecisaoInvalida`. Recusar exige motivo (até 500 caracteres). Cada resolução grava evento `decisao_aprovada`/`decisao_recusada`/`decisao_dispensada` na mesma transação, com a conta e o `detalhe`.
- **Cancelar agendamento** é do criador, só pela página: `cancelar_agendamento` exige publicação `concluida` com `video_id` e `publicar_em` **no futuro** (senão `sem_agendamento`, 409). `YouTubeClient.cancelar_agendamento` ([services/youtube.py](src/forge/services/youtube.py)) lê o `status` do vídeo: `private` com `publishAt` futuro é devolvido sem a data, preservando os outros campos; `private` sem data já está cancelado (sem PUT, a marca local segue, o que permite repetir depois de um timeout); público, não listado ou data vencida levanta `VideoJaPublico`, que vira `DecisaoInvalida('ja_publico')` (409 `ja_publico` na rota), nunca um PUT que despublicaria o vídeo; usa a credencial da conta que clicou. `marcar_agendamento_cancelado` ([services/publicacao.py](src/forge/services/publicacao.py)) tira `publicar_em` do `publicacao.json` e grava `agendamento_cancelado_em`, sob o mesmo `FileLock`. Evento `agendamento_cancelado`. A Mente não reagenda: a run já está concluída (`ja_publicado`).
- **Ferramentas** ([services/mente_canal_ferramentas.py](src/forge/services/mente_canal_ferramentas.py), `_ferramentas_de_plano`): leituras `listar_decisoes`, `calendario` e `propostas_short`, sempre; `gerar_video`, `gerar_shorts_derivados`, `aprovar_short`, `agendar_publicacao` e `propor_promocao` só com a Mente **não pausada** (inclusive em conversa). Texto que volta ao modelo leva `AVISO_DADOS` e passa por `LIMITE_SAIDA`. Os efeitos externos (lote de Shorts, publicar, cancelar) entram por `ExecutoresMente`, que os testes substituem; `executores_reais` usa o `Publicador` e o `YouTubeClient` com a credencial da conta. O contexto do ciclo ganha `decisoes_pendentes`, `recusas_recentes` e `uso_semana`; falha ao montá-lo vira log (`mente_canal_contexto_plano_falhou`) e o ciclo segue sem o bloco.
- **API** ([api/routes/mente_canal_plano.py](src/forge/api/routes/mente_canal_plano.py), `/api/canais/{canal}/mente`, toda rota sob `exigir_canal`): `GET decisoes` (filtro `estado`; devolve todas as pendentes, sem corte, mais as 50 resolvidas mais recentes, cada uma com `decidido_por_nome`; e também `pendentes`), `POST decisoes/{id}/aprovar`, `/recusar` e `/dispensar` (corpo opcional `{motivo}`), `GET calendario` e `POST calendario/{run}/cancelar`. Erros: 404 `decisao_desconhecida` e `run_desconhecida`; 409 `decisao_invalida`, `versao_inexistente`, `sem_agendamento`, `ja_publico` e `reconectar` (inclusive membro sem credencial própria do canal); 422 `motivo_invalido`; 429 `cota_youtube`; 502 `youtube_erro`. O estado da Mente traz `decisoes_pendentes` e `uso_semana`. O dono usado pelo plano é o de quem ativou a Mente; a conta que clicou é a que fica no evento e na credencial do cancelamento.
- **Calendário** (`calendario`): `agendados` (publicação com `publicar_em` futuro, de qualquer origem, com `pode_cancelar`), `em_producao` e `prontos` (concluídas da Mente sem upload, com o estado da decisão), cada um com o fluxo (id, versão, nome, estado). Snapshot ou `publicacao.json` ilegível é pulado com log.
- **Painel**: abas Decisões ([web/components/mente-decisoes.tsx](web/components/mente-decisoes.tsx); Aprovar, Recusar com motivo obrigatório, Dispensar, link para a run) e Calendário ([web/components/mente-calendario.tsx](web/components/mente-calendario.tsx); Agendados com cancelamento em duas etapas, Em produção, Prontos) da página da Mente, com tipos e rótulos em [web/lib/mente-plano.ts](web/lib/mente-plano.ts). O uso da semana fica na Visão geral, que ganhou o bloco de [web/components/mente-visao-plano.tsx](web/components/mente-visao-plano.tsx) (decisões pendentes com atalho, uso semanal, publicações dos próximos 7 dias e o placar). O item `video` da fila linka para a página da run (que já tem player e aba Publicação), sem player embutido. O Board e o formulário de vídeo mostram o estado do fluxo ao lado do nome (`nomeComEstado`); nada é bloqueado para o criador, a trava de publicação é só da Mente.

## Response style

- **Always keep caveman mode active** in your responses to the user (terse, drop articles/filler/pleasantries/hedging; fragments OK). This holds even while a Superpowers skill (brainstorming, systematic-debugging, TDD, etc.) is driving the workflow — run the skill's process *and* keep the caveman voice; they stack, one does not disable the other.
- Caveman applies only to prose addressed to the user. Code, commits, PRs, docs (like this file), and security/destructive-action warnings stay written normally.
- Preserve the user's dominant language: user writes Portuguese → reply Portuguese caveman.

## Conventions

- Domain/state names and log messages are Portuguese; code identifiers mix Portuguese and English. Match the surrounding file.
- Structured logging via `structlog` — `get_logger(__name__)`, key=value fields, never f-strings in log calls.
- Tests mock the model and hit no network; `tests/test_integration.py` is gated on real credentials being present.
