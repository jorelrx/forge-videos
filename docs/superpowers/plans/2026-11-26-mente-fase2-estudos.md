# Mente do canal · Fase 2 (Estudos) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Mente estuda canais de referência — os da lista do criador e os que ela descobre —, guarda tudo o que coletou (canal, vídeos, retratos, outliers, transcrição, thumbnail), registra a própria análise e as lições com confiança limitada por código, e o Studio mostra isso numa aba **Estudos**.

**Architecture:** Uma migração v12 cria as tabelas de estudo. Um coletor (`ColetorPublico`) fala com a YouTube Data API v3, com `youtube-transcript-api` e com o CDN de thumbnails, e devolve dados e unidades de cota gastas. Um serviço (`EstudosMente`) junta coletor e repositório, aplica as regras (teto de busca diário, retratos, outlier) e é a única coisa que as ferramentas novas chamam. O `Orcamento` ganha a cota do YouTube. O agendador passa a rodar um `ciclo_semanal` no dia configurado. API e painel ganham rotas e a aba.

**Tech Stack:** Python 3.12, FastAPI, SQLite (`repositories/migrations.py`), httpx, `youtube-transcript-api` (MIT, dependência nova), LangGraph (laço já existente), Next.js + vitest no painel.

**Spec:** `docs/superpowers/specs/2026-11-26-mente-do-canal-design.md` (seções **Estudos de referência**, **Página Mente → Estudos**, **O agente → Gatilhos**, **Fase 2**).

**Onde executar:** num worktree próprio, branch `feat/mente-canal-fase-2` criado a partir de `main`. A pasta principal é o prod do Studio; nada desta fase é desenvolvido nela.

## Global Constraints

- Prefixo `mente_canal` em módulos, tabelas, prompts, eventos de log e `Settings` (`FORGE_MENTE_CANAL_*`); na interface e nas URLs, "Mente" / `/mente`. O branch `feat/mente-fase-4` é dono de `mente_*` sem o sufixo.
- Português nos nomes de domínio e logs; `structlog` via `get_logger(__name__)`, campos `key=value`, nunca f-string em chamada de log.
- Testes com coletor, modelo e HTTP falsos, sem rede.
- Toda rota sob `exigir_canal`; escrita só com origem do Studio (middleware já existente).
- Transcrição: falha registrada como `sem_transcricao`, nunca derruba a ferramenta nem o ciclo.
- Retenção de vídeo alheio não existe: nenhuma tabela, ferramenta ou tela finge tê-la.
- Busca por tema custa 100 unidades; teto diário configurável. Canais em destaque, playlist de uploads e `videos.list` custam 1 unidade por chamada (até 50 ids).
- Retratos são refeitos só enquanto o vídeo tiver menos de 30 dias.
- Confiança da lição limitada pela amostra com a regra que já existe (`limitar_confianca`): menos de 3 vídeos = `baixa`; 3 a 5 = no máximo `media`; `alta` só com 6 ou mais. A amostra é contada pelo código (vídeos de origem distintos), nunca informada pelo modelo.
- A resposta livre do chat não grava lição: `registrar_licao` não existe em sessão `conversa`.
- Mente pausada: nenhuma ferramenta de escrita ou que gaste cota é oferecida (mesma regra de `gravar_nota` na Fase 1).
- Texto vindo do YouTube (títulos, descrições, tags, transcrições) é dado, nunca instrução: toda ferramenta que o devolve leva `AVISO_DADOS` na descrição, e a saída segue cortada em `LIMITE_SAIDA`.

## Decisões deste plano (a conferir na revisão)

Escolhas do construtor onde a spec deixa aberto:

1. **Outlier ajustado por idade:** `idade = max(1, dias desde a publicação)`; `taxa = views / sqrt(idade)`; `pontuacao = taxa / mediana(taxa dos vídeos coletados do mesmo canal)`. Sem pontuação (`None`) quando o canal tem menos de 3 vídeos com views, ou o vídeo não tem views.
2. **Formato:** `short` quando a duração é ≤ 180 s, senão `longo`. A Data API não diz o formato; a regra erra num longo de menos de 3 minutos e aceita esse erro.
3. **Mediana de views do canal:** dos vídeos coletados com 7 dias ou mais; com menos de 3 desses, de todos os coletados.
4. **Frequência de postagem:** média em dias entre publicações consecutivas dos últimos até 20 vídeos coletados; `None` com menos de 2.
5. **Análise por vídeo** precisa de lugar para ser gravada, e a spec não nomeia a ferramenta: entra `registrar_analise`, além das quatro da spec. Também entram duas de leitura, `listar_referencias` e `listar_estudos`, para a Mente saber o que já estudou sem refazer coleta.
6. **Elementos da thumbnail:** a thumbnail é baixada e mostrada no painel, mas o modelo não a vê nesta fase (o `claude -p` roda sem ferramentas e as mensagens são texto). O campo `elementos_thumbnail` da análise é opcional; mandar a imagem ao modelo fica fora desta fase.
7. **Ciclo semanal:** no dia `FORGE_MENTE_CANAL_DIA_CICLO_SEMANAL` (padrão 6 = domingo, `date.weekday()`), o ciclo das 06:00 é `ciclo_semanal` em vez de `ciclo_diario`. Continua um ciclo por dia, com a mesma marca `ultimo_ciclo_diario`.
8. **Cota do YouTube no orçamento:** `FORGE_MENTE_CANAL_MAX_COTA_CICLO` (padrão 1500 unidades) por sessão e `FORGE_MENTE_CANAL_MAX_BUSCAS_DIA` (padrão 3 buscas = 300 unidades) por canal e dia local. Toda unidade gasta é gravada em `mente_canal_cota`, inclusive a resolução de canal feita pelo criador na página (sessão nula).
9. **Decisões do criador sobre referências** entram em `mente_canal_eventos` com detalhe (id do canal de referência): v12 acrescenta a coluna `detalhe`.
10. **Thumbnails** em `FORGE_MENTE_CANAL_ESTUDOS_DIR` (padrão `data/mente_canal`), em `<dir>/<canal_id>/thumbs/<video_id>.jpg`, servidas por rota da API.

## Review Focus

1. Referência digitada em qualquer forma comum (`@handle`, `youtube.com/@handle`, `youtube.com/channel/UC…`, o id `UC…` puro, com espaços ou barra no fim) resolve para o mesmo canal; texto que não é canal responde 422 `referencia_invalida`, e canal inexistente responde 404 `canal_nao_encontrado`, sem gravar nada.
2. Vídeo com estatísticas ocultas (sem `viewCount`, `likeCount` ou `commentCount`) é coletado com `None` nesses campos, fica fora da mediana e não derruba `estudar_canal`.
3. Estudar o mesmo canal duas vezes atualiza as linhas (upsert) sem duplicar vídeos, e só grava retrato novo de vídeo com menos de 30 dias cujo último retrato tem mais de 20 h.
4. Transcrição indisponível (legenda desligada, vídeo sem fala, IP bloqueado, erro da biblioteca) grava `sem_transcricao` com o motivo; o vídeo é estudado mesmo assim.
5. Teto atingido no meio de um ciclo: busca além do teto diário volta como recusa `cota_busca_esgotada` (o ciclo continua); cota do ciclo esgotada encerra a sessão como `orcamento_esgotado` com `erro_codigo='cota_youtube'`, antes da chamada seguinte.

---

## Mapa de arquivos

| Arquivo | Responsabilidade |
|---|---|
| `src/forge/repositories/migrations.py` (modificar) | `_upgrade_v11_to_v12` |
| `src/forge/repositories/schema.py` (modificar) | tabelas novas na lista conhecida |
| `src/forge/repositories/mente_canal_estudos.py` (criar) | `EstudosRepository`: referências, canais, vídeos, retratos, transcrições, análises, lições, cota |
| `src/forge/repositories/mente_canal.py` (modificar) | eventos com `detalhe`; ações novas |
| `src/forge/domain/mente_canal.py` (modificar) | `TipoSessao` + `ciclo_semanal`; `AcaoEvento` novas |
| `src/forge/domain/mente_canal_estudos.py` (criar) | modelos e cálculos puros: duração ISO 8601, formato, mediana, frequência, outlier, entrada de referência, `Analise`, `Licao` |
| `src/forge/services/youtube.py` (modificar) | leituras públicas da Data API |
| `src/forge/services/mente_canal_coleta.py` (criar) | `ColetorPublico` (protocolo), `coletor_real`, transcrição e thumbnail |
| `src/forge/services/mente_canal_estudos.py` (criar) | `EstudosMente`: regras de estudo, cota e retratos |
| `src/forge/services/mente_canal_execucao.py` (modificar) | cota do YouTube no `Orcamento` |
| `src/forge/services/mente_canal_ferramentas.py` (modificar) | sete ferramentas novas |
| `src/forge/services/mente_canal.py` (modificar) | monta `EstudosMente`, passa orçamento, contexto do ciclo com lições e referências |
| `src/forge/services/agenda_mente_canal.py` (modificar) | escolha diário × semanal |
| `src/forge/prompts/mente_canal_ciclo_semanal.md` (criar), `mente_canal_sistema.md` (modificar) | semente do ciclo semanal; regra sobre estudos |
| `src/forge/infrastructure/config.py` (modificar) | settings novas |
| `src/forge/api/routes/mente_canal_estudos.py` (criar), `api/app.py` (modificar) | rotas de referências e estudos |
| `web/lib/mente-estudos.ts`, `web/components/mente-estudos.tsx` (+ testes) (criar); `web/lib/mente.ts`, `web/components/mente.tsx` (modificar) | aba Estudos |
| `pyproject.toml`, `uv.lock` | `youtube-transcript-api` |
| `CLAUDE.md` | seção da Mente: Fase 2 |

---

### Task 1: Migração v12 e repositório de estudos

**Files:**
- Modify: `src/forge/repositories/migrations.py`, `src/forge/repositories/schema.py`, `src/forge/repositories/mente_canal.py`, `src/forge/domain/mente_canal.py`
- Create: `src/forge/repositories/mente_canal_estudos.py`
- Test: `tests/repositories/test_mente_canal_estudos.py`, `tests/repositories/test_schema.py` (ajustar versão), `tests/repositories/test_mente_canal.py`

**Interfaces:**
- Produces (SQL, v12; todas com `canal_id` = canal do Studio dono da Mente):
  - `mente_canal_referencias(canal_id, ref_canal_id, titulo, handle, estado CHECK IN ('lista','sugerido','descartado'), origem CHECK IN ('criador','destaque','busca','estudo'), origem_detalhe, conta_id, criada_em, atualizada_em, PRIMARY KEY(canal_id, ref_canal_id))`
  - `mente_canal_canais_estudados(canal_id, ref_canal_id, titulo, handle, link, inscritos, total_videos, frequencia_dias REAL, mediana_views REAL, estudado_em, PRIMARY KEY(canal_id, ref_canal_id))`
  - `mente_canal_videos_estudados(canal_id, video_id, ref_canal_id, titulo, link, publicado_em, duracao_s, formato CHECK IN ('longo','short'), views, likes, comentarios, tags_json, descricao, categoria, thumbnail_url, thumbnail_arquivo, transcricao_estado CHECK IN ('ok','sem_transcricao','pendente'), transcricao_motivo, outlier REAL, estudado_em, PRIMARY KEY(canal_id, video_id))`, índice `(canal_id, ref_canal_id)`
  - `mente_canal_retratos(id PK, canal_id, video_id, views, likes, comentarios, coletado_em)`, índice `(canal_id, video_id, coletado_em)`
  - `mente_canal_transcricoes(canal_id, video_id, idioma, texto, coletada_em, PRIMARY KEY(canal_id, video_id))`
  - `mente_canal_analises(id PK, canal_id, video_id, sessao_id REFERENCES mente_canal_sessoes(id), analise_json, criada_em)`
  - `mente_canal_licoes(id PK, canal_id, sessao_id REFERENCES mente_canal_sessoes(id), regra, confianca CHECK IN ('baixa','media','alta'), amostra, videos_json, aplicacoes_json DEFAULT '[]', criada_em)`
  - `mente_canal_cota(id PK, canal_id, sessao_id NULL, operacao, unidades, criado_em)`, índice `(canal_id, criado_em)`
  - `ALTER TABLE mente_canal_eventos ADD COLUMN detalhe TEXT`
- Produces (domínio): `TipoSessao` ganha `"ciclo_semanal"`; `AcaoEvento` ganha `"referencia_adicionada" | "referencia_aceita" | "referencia_descartada" | "referencia_removida"`.
- Produces (`MenteRepository`): `_evento(conn, canal, conta, acao, detalhe: str | None = None)`; `eventos()` devolve `detalhe`; novo `registrar_evento(canal: str, conta: str, acao: AcaoEvento, detalhe: str | None) -> None`.
- Produces (`EstudosRepository(db)`), todos com `canal` como primeiro argumento:
  - `referencia(canal, ref) -> dict | None`; `referencias(canal, estado: str | None = None) -> list[dict]`
  - `salvar_referencia(canal, ref, *, titulo, handle, estado, origem, origem_detalhe, conta) -> dict`: upsert. Regra: se já existe em `lista`, uma sugestão nova (estado `sugerido`) **não** rebaixa; se existe `descartado`, sugestão nova também não muda nada (o criador descartou); `lista` vence sempre.
  - `mudar_estado_referencia(canal, ref, estado) -> dict` (KeyError se não existe); `remover_referencia(canal, ref) -> None` (apaga a linha da lista; os dados estudados ficam)
  - `salvar_canal_estudado(canal, dados: dict) -> None` (upsert); `canal_estudado(canal, ref) -> dict | None`; `canais_estudados(canal) -> list[dict]`
  - `salvar_video(canal, dados: dict) -> None` (upsert por `(canal, video_id)`; `tags` entra como lista e é gravada em `tags_json`); `video(canal, video_id) -> dict | None`; `videos_do_canal(canal, ref) -> list[dict]`; `atualizar_outliers(canal, pontuacoes: dict[str, float | None]) -> None`
  - `videos(canal, *, ref: str | None, formato: str | None, outlier_min: float | None, com_licao: bool | None, desde: str | None, limite: int, ordem: Literal['outlier','data']) -> list[dict]`
  - `gravar_retrato(canal, video_id, views, likes, comentarios, quando: datetime) -> None`; `retratos(canal, video_id) -> list[dict]`; `ultimo_retrato(canal, video_id) -> dict | None`
  - `salvar_transcricao(canal, video_id, idioma, texto) -> None`; `transcricao(canal, video_id) -> dict | None`
  - `gravar_analise(canal, video_id, sessao_id, analise: dict) -> None`; `ultima_analise(canal, video_id) -> dict | None`
  - `gravar_licao(canal, sessao_id, regra, confianca, amostra, videos: list[str]) -> int`; `licoes(canal, limite: int = 50, video_id: str | None = None) -> list[dict]` (mais recente primeiro; `videos` devolvido como lista)
  - `registrar_cota(canal, sessao_id: str | None, operacao: str, unidades: int) -> None`; `cota_do_dia(canal, dia: date, fuso: ZoneInfo, operacao: str | None = None) -> int` (mesma faixa UTC de `custo_do_dia`)

- [ ] **Step 1: Testes que falham**
  - `test_migracao_v12_cria_tabelas_e_coluna_detalhe`: base em v11 com um evento gravado migra para 12; as oito tabelas existem; o evento antigo lê `detalhe is None`.
  - `test_referencia_lista_nao_e_rebaixada_por_sugestao`: salvar `lista` e depois `sugerido` do mesmo `ref` → estado `lista`, origem `criador` mantida.
  - `test_referencia_descartada_nao_volta_como_sugestao`: `descartado` + nova `sugerido` → continua `descartado`; `lista` depois → `lista`.
  - `test_video_upsert_nao_duplica_e_guarda_tags`: duas gravações do mesmo vídeo com views 10 e 20 → uma linha, views 20, `tags == ["a","b"]`.
  - `test_videos_filtra_por_formato_outlier_licao_e_data`: quatro vídeos; filtros combinados devolvem o esperado; `ordem='outlier'` põe `None` por último.
  - `test_licao_guarda_videos_e_lista_por_video`: `licoes(canal, video_id="v2")` só devolve a lição que cita `v2`.
  - `test_cota_do_dia_soma_por_operacao_no_dia_local`: gastos às 23h30 de ontem e 00h10 de hoje (America/Sao_Paulo) caem nos dias certos; `operacao="search"` soma só buscas.
  - `test_registrar_evento_com_detalhe`: `registrar_evento(..., "referencia_aceita", "UCx")` aparece em `eventos()` com `detalhe == "UCx"`; ação desconhecida levanta `ValueError`.
- [ ] **Step 2:** `uv run pytest tests/repositories -k "mente_canal or schema" -q` → falham (tabela/módulo ausente).
- [ ] **Step 3:** Implementar a migração, a lista de tabelas em `schema.py`, as mudanças de `MenteRepository` e `EstudosRepository`, no estilo de `repositories/mente_canal.py` (transação `immediate=True` nas escritas, `_agora()` em UTC ISO).
- [ ] **Step 4:** Mesmo comando → passa; `uv run pytest tests/repositories -q` sem regressão.
- [ ] **Step 5:** Commit `feat(mente-canal): tabelas de estudos (v12)`.

---

### Task 2: Cálculos e modelos de domínio dos estudos

**Files:**
- Create: `src/forge/domain/mente_canal_estudos.py`
- Test: `tests/domain/test_mente_canal_estudos.py`

**Interfaces:**
- Produces:
  - `duracao_segundos(iso: str | None) -> int | None` (ISO 8601 da Data API: `PT1H2M3S`, `PT45S`, `P0D`; inválido → `None`)
  - `formato_por_duracao(segundos: int | None) -> Literal['longo','short'] | None` (≤ 180 → `short`)
  - `mediana(valores: list[float]) -> float | None`
  - `mediana_views(videos: list[dict], agora: datetime) -> float | None` (decisão 3)
  - `frequencia_dias(publicacoes: list[datetime]) -> float | None` (decisão 4)
  - `pontuacoes_outlier(videos: list[dict], agora: datetime) -> dict[str, float | None]` (decisão 1; `videos` com `video_id`, `views`, `publicado_em` ISO)
  - `ReferenciaEntrada`: `interpretar_referencia(texto: str) -> tuple[Literal['id','handle'], str]` — levanta `ValueError("referencia_invalida")`. Aceita `UC` + 22 caracteres `[A-Za-z0-9_-]`, `@handle` (3–30 de `[A-Za-z0-9._-]`), e URLs `youtube.com/@x`, `youtube.com/channel/UC…`, com ou sem `https://`, `www.`, `m.`, barra final ou query.
  - `Analise(BaseModel, extra=forbid)`: `video_id`, `abertura`, `estrutura`, `padrao_titulo`, `por_que_funcionou` (texto 1–1200 cada), `elementos_thumbnail: str | None` (≤ 600)
  - `Licao(BaseModel, extra=forbid)`: `regra` (1–600), `confianca: Confianca`, `videos: list[str]` (1–20 ids, sem vazios)
  - `CUSTO_COTA: dict[str, int] = {"channels": 1, "playlistItems": 1, "videos": 1, "channelSections": 1, "search": 100}`

- [ ] **Step 1: Testes que falham**
  - `test_duracao_iso`: `("PT1H2M3S", 3723)`, `("PT45S", 45)`, `("PT3M", 180)`, `("P0D", 0)`, `("lixo", None)`, `(None, None)`.
  - `test_formato_limite_de_3_minutos`: 180 → `short`; 181 → `longo`; `None` → `None`.
  - `test_outlier_ajusta_por_idade`: com `agora` fixo, vídeos A (100 views, 1 dia), B (100 views, 100 dias), C (400 views, 16 dias) → A tem a maior pontuação; mediana das taxas = 1.0 → pontuação de C == `(400/4)/mediana`.
  - `test_outlier_none_com_poucos_videos_ou_sem_views`: 2 vídeos com views → todos `None`; vídeo com `views=None` → `None` e fora da mediana.
  - `test_mediana_views_ignora_recentes_quando_ha_tres_antigos`.
  - `test_frequencia_media_entre_publicacoes`: publicações a cada 3,5 dias → 3.5; uma só → `None`.
  - `test_interpretar_referencia_formas` (parametrizado com as seis formas do Review Focus 1, todas para o mesmo resultado) e `test_interpretar_referencia_invalida` (`""`, `"https://vimeo.com/x"`, `"youtube.com/watch?v=abc"`, `"UCcurto"`).
- [ ] **Step 2:** `uv run pytest tests/domain/test_mente_canal_estudos.py -q` → falha (módulo ausente).
- [ ] **Step 3:** Implementar funções puras, sem I/O.
- [ ] **Step 4:** Mesmo comando → passa.
- [ ] **Step 5:** Commit `feat(mente-canal): cálculos de estudo (outlier, formato, referência)`.

---

### Task 3: Coletor público (Data API, transcrição, thumbnail)

**Files:**
- Modify: `src/forge/services/youtube.py`, `pyproject.toml`, `uv.lock`
- Create: `src/forge/services/mente_canal_coleta.py`
- Test: `tests/services/test_youtube_publico.py`, `tests/services/test_mente_canal_coleta.py`

**Interfaces:**
- Consumes: `CUSTO_COTA`, `duracao_segundos` (Task 2); `YouTubeClient._com_tentativas/_pedir/_cabecalhos`.
- Produces (`YouTubeClient`, cada método devolve dados já normalizados; levanta as exceções `YouTube*` existentes):
  - `canal_publico(*, canal_id: str | None = None, handle: str | None = None) -> dict | None` — `channels.list part=snippet,statistics,contentDetails` com `id` ou `forHandle`; `{id, titulo, handle, inscritos, total_videos, playlist_uploads}`; inscritos ocultos → `None`; sem item → `None`.
  - `uploads(playlist_id: str, maximo: int) -> list[str]` — ids em ordem, paginando até `maximo` (≤ 200).
  - `videos_publicos(ids: list[str]) -> list[dict]` — lotes de 50; `{video_id, ref_canal_id, titulo, descricao, tags, categoria, publicado_em, duracao_iso, views, likes, comentarios, thumbnail_url}` (estatística ausente → `None`; thumbnail: `maxres`, `high`, `medium`, `default`, nessa ordem).
  - `canais_em_destaque(canal_id: str) -> list[str]` — `channelSections.list part=contentDetails`, ids de todas as seções com `contentDetails.channels`.
  - `buscar_canais(consulta: str, maximo: int) -> list[dict]` — `search.list part=snippet type=channel`, `{id, titulo}`.
- Produces (`mente_canal_coleta.py`):
  - `@dataclass Coleta[T]`: `dados: T`, `unidades: int`, `operacoes: list[tuple[str, int]]`
  - `class ColetorPublico(Protocol)`: `canal(*, canal_id=None, handle=None) -> Coleta[dict | None]`; `videos_recentes(playlist_id: str, maximo: int) -> Coleta[list[dict]]`; `videos(ids: list[str]) -> Coleta[list[dict]]`; `destaques(canal_id: str) -> Coleta[list[str]]`; `buscar(consulta: str, maximo: int) -> Coleta[list[dict]]`; `transcricao(video_id: str) -> ResultadoTranscricao`; `baixar_thumbnail(url: str, destino: Path) -> bool`
  - `@dataclass ResultadoTranscricao`: `estado: Literal['ok','sem_transcricao']`, `idioma: str | None`, `texto: str | None`, `motivo: str | None`
  - `coletor_real(youtube: YouTubeClient, *, transcritor=None, http=None) -> ColetorPublico` — `unidades` somadas por `CUSTO_COTA`, uma entrada em `operacoes` por chamada HTTP feita.
  - Transcrição: `youtube_transcript_api.YouTubeTranscriptApi().fetch(video_id, languages=("pt", "pt-BR", "en", "de", "es"))`, texto = trechos juntos por espaço; **qualquer** exceção → `sem_transcricao` com `motivo=type(e).__name__`. Conferir a assinatura na versão instalada antes de escrever.
  - Thumbnail: GET sem autenticação, só `https://i.ytimg.com/` ou `https://i9.ytimg.com/`; outro host ou resposta não-imagem → `False`; grava atômico (tmp + replace).

- [ ] **Step 1:** `uv add "youtube-transcript-api>=1.2"`.
- [ ] **Step 2: Testes que falham** (httpx `MockTransport`)
  - `test_canal_publico_por_handle_envia_forHandle_e_normaliza`; `test_canal_publico_inexistente_devolve_none`; `test_inscritos_ocultos_viram_none`.
  - `test_uploads_pagina_ate_o_maximo`: duas páginas de 50, `maximo=70` → 70 ids, duas chamadas.
  - `test_videos_publicos_em_lotes_de_50_e_estatistica_ausente`: 60 ids → duas chamadas; vídeo sem `likeCount` → `likes is None`.
  - `test_coletor_conta_unidades`: `videos` com 60 ids → `unidades == 2`; `buscar` → 100.
  - `test_transcricao_falha_vira_sem_transcricao`: transcritor falso que levanta `RuntimeError` → `estado='sem_transcricao'`, `motivo='RuntimeError'`.
  - `test_transcricao_junta_trechos`.
  - `test_thumbnail_recusa_host_fora_do_cdn` e `test_thumbnail_grava_arquivo`.
- [ ] **Step 3:** `uv run pytest tests/services/test_youtube_publico.py tests/services/test_mente_canal_coleta.py -q` → falha.
- [ ] **Step 4:** Implementar.
- [ ] **Step 5:** Mesmo comando → passa.
- [ ] **Step 6:** Commit `feat(mente-canal): coletor público do YouTube com transcrição e thumbnail`.

---

### Task 4: Serviço de estudos e cota no orçamento

**Files:**
- Create: `src/forge/services/mente_canal_estudos.py`
- Modify: `src/forge/services/mente_canal_execucao.py`, `src/forge/infrastructure/config.py`
- Test: `tests/services/test_mente_canal_estudos.py`, `tests/services/test_mente_canal_execucao.py`

**Interfaces:**
- Consumes: `EstudosRepository` (Task 1); domínio (Task 2); `ColetorPublico`, `Coleta`, `ResultadoTranscricao` (Task 3); `RecusaRegra`.
- Produces (`Settings`): `mente_canal_max_cota_ciclo: int = Field(1500, gt=0)`, `mente_canal_max_buscas_dia: int = Field(3, ge=0)`, `mente_canal_dia_ciclo_semanal: int = Field(6, ge=0, le=6)`, `mente_canal_estudos_dir: Path = Path("data/mente_canal")`, `mente_canal_videos_por_canal: int = Field(30, ge=1, le=200)`.
- Produces (`Orcamento`): `LimitesOrcamento.max_cota: int` (novo, obrigatório); `registrar_cota(unidades: int) -> None`; `uso.cota` (novo campo `cota: int = 0` em `Uso`); `esgotado()` devolve `"cota_youtube"` quando `cota >= max_cota`, testado depois de `ferramentas` e antes de `tokens`.
- Produces (`EstudosMente`):
  - `__init__(self, repo: EstudosRepository, coletor: ColetorPublico, canal: str, *, sessao_id: str | None, orcamento: Orcamento | None, settings, agora: Callable[[], datetime])`
  - `resolver_referencia(texto: str, conta: str) -> dict` — `interpretar_referencia` + `coletor.canal`; `ValueError('referencia_invalida')` / `KeyError('canal_nao_encontrado')`; grava `lista`, origem `criador`.
  - `estudar_canal(ref: str, max_videos: int | None) -> dict` — coleta canal, uploads (até `max_videos` ou `mente_canal_videos_por_canal`), vídeos, destaques; grava canal (frequência, mediana), vídeos (formato, link `https://www.youtube.com/watch?v=<id>`, `transcricao_estado='pendente'` só para vídeo novo), retratos conforme a regra, outliers de todos os vídeos do canal; destaques entram como `sugerido` origem `destaque` com `origem_detalhe=ref`; o próprio `ref`, se não estava na tabela, entra como `sugerido` origem `estudo`. Recusa `RecusaRegra('canal_desconhecido')` se a Data API não acha o canal. Devolve `{canal, videos_coletados, top_outliers: [até 10 {video_id, titulo, views, outlier, formato}], sugeridos_novos: [ids], cota_usada}`.
  - `buscar_canais(consulta: str, maximo: int) -> dict` — antes de chamar, se `cota_do_dia(operacao="search") >= 100 * max_buscas_dia` → `RecusaRegra('cota_busca_esgotada')`; resultados entram `sugerido` origem `busca` com `origem_detalhe=consulta`; devolve `{canais: [{id, titulo, estado}], cota_usada}`.
  - `estudar_video(video_id: str) -> dict` — vídeo já coletado: atualiza estatística (1 unidade) e retrato; vídeo novo: coleta e grava (outlier `None` se o canal dele não foi estudado); baixa a thumbnail se ainda não há arquivo; busca transcrição se `transcricao_estado != 'ok'`; devolve `{video: {...}, transcricao: {estado, idioma, trecho (até 6000 caracteres), caracteres_total, motivo}, analise_anterior, licoes, cota_usada}`.
  - `registrar_analise(analise: Analise) -> dict` — vídeo precisa estar coletado (`RecusaRegra('video_nao_estudado')`).
  - `registrar_licao(licao: Licao) -> dict` — todo id de `videos` precisa estar coletado (`RecusaRegra('video_nao_estudado', ids faltando)`); `amostra = len(set(videos))`; `confianca = limitar_confianca(...)`; devolve `{licao_id, confianca, amostra}`.
  - `listar_estudos(ref: str | None, formato, outlier_min, limite) -> dict` e `listar_referencias() -> dict` — leitura, sem cota.
  - Toda `Coleta` passa por `_gastar(coleta)`: grava cada operação em `mente_canal_cota` e chama `orcamento.registrar_cota(coleta.unidades)` quando há orçamento.
  - Regra de retrato: grava se `idade < 30 dias` e (`ultimo_retrato is None` ou mais de 20 h antes de `agora()`).

- [ ] **Step 1: Testes que falham** (coletor falso que conta chamadas; relógio fixo)
  - `test_estudar_canal_grava_canal_videos_outliers_e_sugere_destaques`.
  - `test_estudar_canal_duas_vezes_nao_duplica_e_respeita_regra_de_retrato` (Review Focus 3: 2ª coleta 2 h depois → sem retrato novo; 21 h depois → retrato só dos vídeos com menos de 30 dias).
  - `test_estatistica_oculta_nao_derruba_estudo` (Review Focus 2).
  - `test_busca_alem_do_teto_e_recusada_sem_chamar_coletor` (Review Focus 5).
  - `test_estudar_video_sem_transcricao_grava_motivo_e_segue` (Review Focus 4).
  - `test_estudar_video_trecho_de_transcricao_cortado_em_6000`.
  - `test_licao_amostra_contada_pelo_codigo`: modelo diz `alta` com 2 vídeos repetidos (`["v1","v1","v2"]`) → `amostra == 2`, `confianca == "baixa"`.
  - `test_licao_com_video_nao_estudado_e_recusada`.
  - `test_resolver_referencia_invalida_e_inexistente` (Review Focus 1, lado do serviço: nada gravado nos dois casos).
  - `test_toda_unidade_vai_para_a_tabela_e_o_orcamento`.
  - Em `test_mente_canal_execucao.py`: `test_cota_esgota_orcamento` (`max_cota=3`, `registrar_cota(3)` → `esgotado() == "cota_youtube"`).
- [ ] **Step 2:** `uv run pytest tests/services/test_mente_canal_estudos.py tests/services/test_mente_canal_execucao.py -q` → falha.
- [ ] **Step 3:** Implementar; atualizar quem constrói `LimitesOrcamento` (em `services/mente_canal.py` passa `max_cota=settings.mente_canal_max_cota_ciclo`; fixtures de teste existentes ganham `max_cota`).
- [ ] **Step 4:** Mesmo comando → passa; `uv run pytest tests/services tests/agents -q` sem regressão.
- [ ] **Step 5:** Commit `feat(mente-canal): serviço de estudos com teto de cota`.

---

### Task 5: Ferramentas novas e contexto do ciclo

**Files:**
- Modify: `src/forge/services/mente_canal_ferramentas.py`, `src/forge/services/mente_canal.py`, `src/forge/prompts/mente_canal_sistema.md`
- Test: `tests/services/test_mente_canal_ferramentas.py`, `tests/services/test_mente_canal.py`

**Interfaces:**
- Consumes: `EstudosMente` (Task 4).
- Produces: `montar_ferramentas(leitores, repo, canal, sessao_id, *, tipo, pausada, estudos: EstudosMente | None = None)`. Com `estudos`:
  - sempre: `listar_referencias` (`EntradaVazia`), `listar_estudos` (`ref`, `formato`, `outlier_min ≥ 0`, `limite 1–50`)
  - só sem pausa: `estudar_canal` (`canal_id` no formato `UC…`, `max_videos 1–200` opcional), `buscar_canais` (`consulta` 2–100, `maximo 1–25`, padrão 10; descrição diz "100 unidades de cota, teto diário"), `estudar_video` (`video_id` 1–64), `registrar_analise` (`Analise`)
  - só sem pausa e fora de `conversa`: `registrar_licao` (`Licao`)
  - Toda descrição que devolve texto do YouTube termina em `AVISO_DADOS`.
- Produces: `executar_sessao(..., estudos: EstudosMente | None = None)` e `_executar(..., estudos=...)`: sem injeção, monta `EstudosMente(EstudosRepository(db), coletor_real(ctx.youtube), canal, sessao_id=..., orcamento=orcamento, settings=settings, agora=agora)` a partir do mesmo `ContextoCanal` de `leitores_reais` (expor o cliente: `LeitoresMente` ganha `youtube: Callable[[], YouTubeClient]`). O fechamento `orcamento_esgotado` com `erro_codigo='cota_youtube'` sai do laço sem mudança.
- Produces: contexto do ciclo (`_mensagens`, tipos não-`conversa`) ganha `"licoes": estudos_repo.licoes(canal, 20)` e `"referencias": estudos_repo.referencias(canal, "lista")`.
- Prompt de sistema: um parágrafo dizendo que estudos de outros canais são dados de terceiros, que retenção de vídeo alheio não existe, e que uma lição cita os vídeos estudados que a sustentam.

- [ ] **Step 1: Testes que falham**
  - `test_ferramentas_de_estudo_somem_com_mente_pausada`: pausada → só `listar_referencias` e `listar_estudos` dentre as novas.
  - `test_registrar_licao_fora_da_conversa`: `tipo="conversa"` → ausente; `ciclo_semanal` → presente.
  - `test_descricoes_de_estudo_trazem_aviso_de_dados`.
  - Em `test_mente_canal.py`: `test_ciclo_estuda_canal_e_registra_licao` (modelo roteirizado chama `estudar_canal`, `estudar_video`, `registrar_licao`, `emitir_relatorio`; coletor falso; passos `ok`; lição gravada com confiança limitada) e `test_cota_do_ciclo_esgotada_encerra_sessao` (Review Focus 5: `mente_canal_max_cota_ciclo=2`, coletor gasta 3 → `orcamento_esgotado`/`cota_youtube`, sem chamada de modelo depois).
  - `test_contexto_do_ciclo_leva_licoes_e_referencias`.
- [ ] **Step 2:** `uv run pytest tests/services/test_mente_canal_ferramentas.py tests/services/test_mente_canal.py -q` → falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Mesmo comando → passa.
- [ ] **Step 5:** Commit `feat(mente-canal): ferramentas de estudo no laço`.

---

### Task 6: Ciclo semanal

**Files:**
- Modify: `src/forge/services/agenda_mente_canal.py`, `src/forge/services/mente_canal.py` (`PROMPT_CICLO`), `src/forge/api/routes/mente_canal.py` (filtro `tipo` já aceita `TipoSessao`)
- Create: `src/forge/prompts/mente_canal_ciclo_semanal.md`
- Test: `tests/services/test_agenda_mente_canal.py`

**Interfaces:**
- Produces: `tipo_do_ciclo(dia: date, *, dia_semanal: int) -> Literal['ciclo_diario','ciclo_semanal']`; `_disparar` usa `tipo_do_ciclo(hoje, dia_semanal=settings.mente_canal_dia_ciclo_semanal)`. `PROMPT_CICLO["ciclo_semanal"] = "mente_canal_ciclo_semanal"`.
- Prompt semanal (semente da spec): ler notas, lições e referências; estudar os canais da lista ainda não estudados ou estudados há mais de 7 dias; descobrir canais (destaques antes de busca, por custo); estudar os outliers mais altos (vídeo e transcrição) e registrar a análise; revisar as lições à luz do que coletou; emitir o relatório da semana com o que estudou e as lições novas. Mesmo tom e mesmas regras do diário.

- [ ] **Step 1: Testes que falham**
  - `test_domingo_roda_semanal_e_resto_diario`: `date(2026, 11, 29)` (domingo) → `ciclo_semanal`; `date(2026, 11, 30)` → `ciclo_diario`.
  - `test_agendador_abre_sessao_semanal_no_dia`: `rodar_uma_vez` num domingo às 06:05 abre sessão com `tipo == "ciclo_semanal"` e marca o dia; segunda volta no mesmo dia não abre outra.
  - `test_prompt_semanal_existe` (`load_prompt("mente_canal_ciclo_semanal")` não vazio).
- [ ] **Step 2:** `uv run pytest tests/services/test_agenda_mente_canal.py -q` → falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Mesmo comando → passa.
- [ ] **Step 5:** Commit `feat(mente-canal): ciclo semanal de estudos`.

---

### Task 7: Rotas de referências e estudos

**Files:**
- Create: `src/forge/api/routes/mente_canal_estudos.py`
- Modify: `src/forge/api/app.py` (incluir o router), `tests/api/test_mente_canal.py` (helpers, se preciso)
- Test: `tests/api/test_mente_canal_estudos.py`

**Interfaces:**
- Consumes: `EstudosMente.resolver_referencia`, `EstudosRepository`, `MenteRepository.registrar_evento`.
- Produces (prefixo `/canais/{canal_id}/mente`, toda rota chama `exigir_canal` primeiro; coletor injetável por `request.app.state.coletor_mente`, senão `coletor_real` com o `ContextoCanal` da conta atual):
  - `GET /referencias` → `{referencias: [...]}` (todas, com estado)
  - `POST /referencias` corpo `{entrada: str (1–200)}` → 201 com a referência; 422 `{"error": {"code": "referencia_invalida"}}`; 404 `canal_nao_encontrado`; 409 `reconectar` quando o canal do Studio está sem credencial válida. Evento `referencia_adicionada` com o id.
  - `POST /referencias/{ref}/aceitar` e `/descartar` → 200 com a referência; 404 se não existe; eventos `referencia_aceita` / `referencia_descartada`.
  - `DELETE /referencias/{ref}` → 204; evento `referencia_removida`.
  - `GET /estudos/canais` → `{canais: [...]}`
  - `GET /estudos/videos?ref=&formato=longo|short&outlier_min=&com_licao=&desde=YYYY-MM-DD&ordem=outlier|data&limite=1..100` → `{videos: [...]}`
  - `GET /estudos/videos/{video_id}` → `{video, retratos, analise, licoes, transcricao: {estado, idioma, texto, motivo}}`; 404 se não coletado
  - `GET /estudos/videos/{video_id}/thumbnail` → `FileResponse` `image/jpeg`; 404 sem arquivo; o caminho é montado do id validado (`[A-Za-z0-9_-]{1,64}`), nunca de entrada livre
  - `GET /estudos/licoes?video_id=` → `{licoes: [...]}`
- Mesmo formato de erro de `_erro` em `routes/mente_canal.py` (reusar o helper).

- [ ] **Step 1: Testes que falham** (cliente de teste do Studio com sessão e vínculo, como em `tests/api/test_mente_canal.py`; coletor falso)
  - `test_adicionar_referencia_por_url_grava_lista_e_evento`.
  - `test_adicionar_referencia_invalida_422_e_inexistente_404_sem_gravar` (Review Focus 1, lado da API).
  - `test_aceitar_descartar_remover_referencia`.
  - `test_rotas_exigem_vinculo_do_canal` (outro canal → 403/404 como as rotas da Fase 1).
  - `test_post_sem_origem_do_studio_403`.
  - `test_videos_com_filtros_e_detalhe_com_retratos_e_transcricao`.
  - `test_thumbnail_404_sem_arquivo_e_200_com_arquivo`.
  - `test_video_id_com_barra_ou_ponto_ponto_e_recusado` (`..%2F..` → 404 sem tocar disco).
- [ ] **Step 2:** `uv run pytest tests/api/test_mente_canal_estudos.py -q` → falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Mesmo comando → passa; `uv run pytest tests/api -q` sem regressão.
- [ ] **Step 5:** Commit `feat(mente-canal): rotas de referências e estudos`.

---

### Task 8: Aba Estudos no painel

**Files:**
- Create: `web/lib/mente-estudos.ts`, `web/components/mente-estudos.tsx`, `web/components/mente-estudos.test.tsx`
- Modify: `web/lib/mente.ts` (`TipoSessao` + `"ciclo_semanal"`, rótulo "Ciclo semanal"; `AcaoMente` + ações de referência), `web/components/mente.tsx` (aba `estudos` entre Visão geral e Log), `web/components/mente-log.tsx` (rótulo do tipo novo, eventos com `detalhe`), `web/app/globals.css`

**Interfaces:**
- Consumes: rotas da Task 7; `urlMente`, `mensagemDeErro`, `rotuloConfianca`, `rotuloAmostra`, `formatarDataHora` de `web/lib/mente.ts`.
- Produces: `AbaMente = "visao" | "estudos" | "log"`; `MenteEstudos({canal})` com três vistas (botões segmentados **Canais / Vídeos / Lições**) e, no topo, o bloco **Referências**:
  - Referências: campo "Canal do YouTube (link, @handle ou ID)" + **Adicionar**; lista do criador; seção "Sugeridos pela Mente" com origem (destaque de X / busca "Y" / estudo) e **Aceitar** / **Descartar**; remover da lista. Erros 422/404/409 mostram a mensagem do servidor.
  - Canais: nome com link, inscritos, vídeos, frequência ("1 vídeo a cada 3,5 dias"), mediana de views, estudado em; clicar filtra Vídeos por esse canal.
  - Vídeos: filtros canal, formato, "só outliers (≥ 2×)", com lição, publicado desde; cartões com thumbnail (rota da API), título, canal, data, views, pontuação "2,4× a mediana"; clicar abre o detalhe: todos os campos coletados, curva de views pelos retratos (SVG simples; com menos de 2 retratos, o texto "Sem histórico ainda"), análise da Mente, lições que citam o vídeo, transcrição recolhível com o idioma ou "Sem transcrição (motivo)".
  - Lições: regra, confiança com amostra, vídeos de origem (links para o detalhe), data.
  - Sem nada estudado: "A Mente ainda não estudou nenhum canal. Adicione referências acima; o ciclo semanal estuda a lista."
  - Nenhum indicador de retenção para vídeo alheio.

- [ ] **Step 1: Testes que falham** (vitest + Testing Library, `fetch` falso, no padrão de `mente-log.test.tsx`)
  - `adiciona referência e mostra na lista`; `mostra erro 422 do servidor`.
  - `aceita sugestão e ela passa para a lista`.
  - `filtra vídeos por outlier e abre detalhe com transcrição`.
  - `detalhe sem retratos mostra "Sem histórico ainda"`.
  - `estado vazio orienta a adicionar referências`.
  - Em `mente.test.tsx`: `aba Estudos aparece e navega por teclado` (setas, como as outras abas).
- [ ] **Step 2:** `npm --prefix web test -- mente` → falha.
- [ ] **Step 3:** Implementar, seguindo as classes e o padrão visual das abas existentes.
- [ ] **Step 4:** `npm --prefix web test` e `npm --prefix web run lint` → passam.
- [ ] **Step 5:** Commit `feat(studio): aba Estudos da Mente`.

---

### Task 9: Documentação e verificação final

**Files:**
- Modify: `CLAUDE.md` (seção da Mente: Fase 2 — tabelas, coletor, regras de cota e retrato, ciclo semanal, decisões 1–10 deste plano); `docs/superpowers/specs/2026-11-26-mente-do-canal-design.md` (marcar a Fase 2 como entregue e apontar para este plano)

- [ ] **Step 1:** Escrever as duas atualizações.
- [ ] **Step 2:** `uv run pytest -q` → tudo passa (o teste `test_timeout_terminates_descendant_process` é instável; se falhar, rodar sozinho e registrar).
- [ ] **Step 3:** `npm --prefix web test` e `npm --prefix web run lint` → passam.
- [ ] **Step 4:** Commit `docs(mente-canal): fase 2 (estudos)`.
