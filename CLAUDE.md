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
uv run forge roteiro --provider lm-studio   # CLI segue o .env/flags; o Studio vence o .env quando há escolha em Serviços › Modelos
uv run forge roteiro --retomar output/runs/<ts>-<slug>   # resume a prior run from disk
uv run forge auth youtube status         # check the channel link made in the Studio (Entrar com Google)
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

Providers: `anthropic` (API key), `openai`, `lm-studio`, `codex` (ChatGPT subscription) and `claude` (Claude subscription, only through the official `claude -p`, never the OAuth token directly). Keys never cross providers: a missing key fails with `API key ausente para o provider '<name>'`. The reviewer uses the writer's model. Studio users pick the Production and Mente models in Serviços › Modelos (table `configuracao_modelos`, which beats `.env`); the CLI reads only `.env` and flags. Full detail: [docs/arquitetura/providers.md](docs/arquitetura/providers.md).

### Prompts & skills

- **Prompts** ([prompts/](src/forge/prompts/)) are markdown loaded by name via `load_prompt()`. Editing a prompt needs no Python change.
- **Skills** ([skills/](src/forge/skills/)) are markdown with frontmatter (`nome`, `dono`, `dominio`) and sections `Critérios` / `Anti-padrões` / `Procedimento`. `load_skills()` injects them into prompts. Key rule: the **`Procedimento` section is only shown to the owning agent** (`dono`) — it's the boundary between what a *producer* agent sees and what a *reviewer* must not. An unrecognized section title raises rather than passing silently.

### Canal: Conquistas Cósmicas

One channel, no multi-channel abstraction. Voice lives in [skills/canal.md](src/forge/skills/canal.md) (second person, calm, no hype, soft CTA only in Espelho and Fecho); one reference per editorial axis in `skills/conquistas-cosmicas/references/<eixo>.md` (guidance, **not** evidence: only an acervo passage is). Section word targets in [domain/roteiro.py](src/forge/domain/roteiro.py) sum to 1,600–2,450 words; retention gates in [services/qualidade_roteiro.py](src/forge/services/qualidade_roteiro.py). Theme selector, citations and packaging: [docs/arquitetura/canal.md](docs/arquitetura/canal.md).

## Subsystem docs ([docs/arquitetura/](docs/arquitetura/))

Each subsystem has its own file. **Read the file before changing that subsystem**, and when you change behavior, update that file (not this one). The titles below are the section names other docs refer to ("ver ...").

| Area | File | Covers |
|---|---|---|
| Providers | [providers.md](docs/arquitetura/providers.md) | `claude -p` isolation, model choice per screen, keys per provider |
| Canal | [canal.md](docs/arquitetura/canal.md) | theme selector, citations, packaging (embalagem) |
| Acervo | [acervo.md](docs/arquitetura/acervo.md) | research source, relevance judge, gap files |
| Vídeo: broker, plano de mídia e manifesto | [video-midia.md](docs/arquitetura/video-midia.md) | narration slicing, parallel stages, GPU broker, TTS server |
| Acabamento do vídeo | [video-acabamento.md](docs/arquitetura/video-acabamento.md) | crossfade, tail, music, source cards, subtitles, thumbnail, video editing |
| Log detalhado | [log-detalhado.md](docs/arquitetura/log-detalhado.md) | per-call model logs, Atividade dock |
| Gráficos do painel | [painel-graficos.md](docs/arquitetura/painel-graficos.md) | hand-drawn SVG chart kit and its rules |
| Linha do tempo do canal | [linha-do-tempo.md](docs/arquitetura/linha-do-tempo.md) | `atividades` table, `marco_*` builders, backfill, page |
| Análise por fluxo | [analise-fluxos.md](docs/arquitetura/analise-fluxos.md) | production summary per run, flow comparison page |
| Histórico de métricas por vídeo | [metricas-video.md](docs/arquitetura/metricas-video.md) | Analytics collection, retention, traffic, Reporting API |
| Vídeos e insights (painel) | [painel-insights.md](docs/arquitetura/painel-insights.md) | channel and video pages |
| Publicação no YouTube | [publicacao-youtube.md](docs/arquitetura/publicacao-youtube.md) | upload, single login, channel credential |
| Shorts | [shorts.md](docs/arquitetura/shorts.md) | `PerfilFormato`, derived Shorts, Short publishing order |
| Mente do canal, Fase 1 | [mente-1-base.md](docs/arquitetura/mente-1-base.md) | Mente model, budget, sessions, tools, panel |
| Mente do canal, Fase 2: Estudos | [mente-2-estudos.md](docs/arquitetura/mente-2-estudos.md) | studying other channels, quota, lessons |
| Mente do canal, Fase 3: Experimentos | [mente-3-experimentos.md](docs/arquitetura/mente-3-experimentos.md) | flow versions, windows D+7/D+28, scoreboard, target metric |
| Mente do canal, Fase 4: Plano e execução | [mente-4-plano.md](docs/arquitetura/mente-4-plano.md) | video generation, weekly limits, decisions queue, video request |
| Mente do canal: coleta aberta | [mente-coleta-aberta.md](docs/arquitetura/mente-coleta-aberta.md) | yt-dlp, autocomplete, demand, circuit breaker |
| Mente do canal: variedade dos longos | [mente-variedade.md](docs/arquitetura/mente-variedade.md) | history, rotation locks, novelty judge, families |
| Mente do canal: agentes e fila | [mente-agentes-fila.md](docs/arquitetura/mente-agentes-fila.md) | five agents, per-agent caps, queue, scheduler |
| Mente do canal: quadro de indicações | [mente-indicacoes.md](docs/arquitetura/mente-indicacoes.md) | topic board, `verificar_tema` modes, `indicar_pauta` |
| Mente do canal: agenda de publicação | [mente-agenda.md](docs/arquitetura/mente-agenda.md) | publishing dates by code, toggle, pending items |

Plans and specs for each feature are in [docs/superpowers/](docs/superpowers/).

## Traps (break things when forgotten)

Short list of rules that cross subsystems; the detail and the reason are in the linked doc.

- **`claude` provider**: every call runs `claude -p --safe-mode --strict-mcp-config --tools ""` in an empty dir under `%TEMP%/forge-claude/`, outside the repo, with `*_API_KEY` and `CLAUDECODE`/`CLAUDE_CODE_*` stripped. Errors are decided by `is_error`, never `subtype`. ([providers.md](docs/arquitetura/providers.md))
- **Formats**: no executor, agent or gate tests `formato == "short"`; read fields of `PerfilFormato`. Long and Short are never on the same scale (charts, medians, scoreboard). ([shorts.md](docs/arquitetura/shorts.md))
- **Run snapshot**: a new top-level key the Mente writes into `config_snapshot` must go into `CHAVES_DA_MENTE` ([executors/preparacao.py](src/forge/executors/preparacao.py)), or every Mente run fails the strict `StudioPreset`. Run snapshots validate with `extra="forbid"`: never add a field to `FluxoGeracao.model_dump`. ([mente-variedade.md](docs/arquitetura/mente-variedade.md), [mente-3-experimentos.md](docs/arquitetura/mente-3-experimentos.md))
- **Migrations**: bump `LATEST_SCHEMA_VERSION` in [repositories/migrations.py](src/forge/repositories/migrations.py). Prod runs from this folder and a migration needs prod stopped (creator's decision).
- **Settings read at startup**: the worker (`FORGE_IMAGE_PROVIDER`, `FORGE_ETAPAS_PARALELAS`) and the Mente scheduler (agent hours, Experimentos day, timezone) need a restart after `.env` changes; stage child processes reread `.env`. ([video-midia.md](docs/arquitetura/video-midia.md), [mente-agentes-fila.md](docs/arquitetura/mente-agentes-fila.md))
- **Acervo**: no web fallback, ever. Down acervo raises `AcervoIndisponivel`. ([acervo.md](docs/arquitetura/acervo.md))
- **Windows command line limit**: long payloads go by file (system prompt of `claude -p`, ffmpeg `-/filter_complex`).
- **TTS contract**: `voice_ref`/`reference_text` go at the top level of the JSON; inside `options` the server ignores them and still returns 200. ([video-midia.md](docs/arquitetura/video-midia.md))
- **Mente sessions**: one `em_andamento` per channel is a SQLite partial unique index, not an `if`. A model call never runs inside `db.transaction(...)`. Limits (daily/weekly generation, publications, rotation locks) are checked inside the transaction that creates the run. ([mente-1-base.md](docs/arquitetura/mente-1-base.md), [mente-agentes-fila.md](docs/arquitetura/mente-agentes-fila.md))
- **Mente tools**: a tool that writes or spends quota goes into `ESCRITA` ([services/mente_canal_ferramentas.py](src/forge/services/mente_canal_ferramentas.py)) so pause is checked at call time. Text from YouTube is data, never instruction (`AVISO_DADOS`). Output is cut at `LIMITE_SAIDA` (8000): a tool returning JSON needs its own size guard so the cut never breaks the JSON. Confidence is capped by code (`limitar_confianca`), never by the model.
- **Activity timeline**: write only through `registrar_marco`, which never raises; inside a transaction, use the same connection. ([linha-do-tempo.md](docs/arquitetura/linha-do-tempo.md))
- **Analytics reads**: analysis pages and Mente tools read only what is stored; only the routes listed in [metricas-video.md](docs/arquitetura/metricas-video.md) schedule a background collection, and none waits for YouTube. D+7/D+28 and channel medians always come from `mente_canal_janelas` (via `base_publico`).
- **Panel charts**: any grid of side-by-side panels uses `minmax(0, 1fr)` tracks, never `auto` (`.grafico` has `contain: inline-size`). ([painel-graficos.md](docs/arquitetura/painel-graficos.md))
- **Publishing**: always private or scheduled, never public immediately. A started upload is resumed, never restarted (no second video). ([publicacao-youtube.md](docs/arquitetura/publicacao-youtube.md))

## Response style

- **Always keep caveman mode active** in your responses to the user (terse, drop articles/filler/pleasantries/hedging; fragments OK). This holds even while a Superpowers skill (brainstorming, systematic-debugging, TDD, etc.) is driving the workflow — run the skill's process *and* keep the caveman voice; they stack, one does not disable the other.
- Caveman applies only to prose addressed to the user. Code, commits, PRs, docs (like this file), and security/destructive-action warnings stay written normally.
- Preserve the user's dominant language: user writes Portuguese → reply Portuguese caveman.

## Conventions

- Domain/state names and log messages are Portuguese; code identifiers mix Portuguese and English. Match the surrounding file.
- Structured logging via `structlog` — `get_logger(__name__)`, key=value fields, never f-strings in log calls.
- Tests mock the model and hit no network; `tests/test_integration.py` is gated on real credentials being present.
