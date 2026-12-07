# Histórico de métricas por vídeo (Projeto 4) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Guardar no banco, por vídeo e por dia, as métricas do YouTube Analytics que hoje só existem como último retrato (views, views engajadas, minutos, duração média, percentual assistido, curtidas, comentários, compartilhamentos, inscritos), a curva de retenção com a retenção relativa, a origem do tráfego e a retenção na abertura; ampliar as janelas D+7/D+28 com as métricas novas; e testar a Reporting API para impressões e taxa de cliques.

**Architecture:** Uma coleta de fundo (`services/coleta_metricas.py`) disparada pelo mecanismo `leitura()` com um tipo novo, pelo botão de sincronizar e pela ferramenta `atualizar_placar`, lê o Analytics vídeo a vídeo com teto e prazo, e grava em tabelas novas (v19). Funções puras calculam a retenção na abertura e as taxas por mil. As janelas fechadas continuam em `mente_canal_janelas`, agora com todas as métricas. Nenhuma rota de leitura chama o YouTube na requisição. A Reporting API entra por último, com um job criado na conta do criador (autorizado por ele em 2026-12-05).

**Tech Stack:** Python 3.12, FastAPI, SQLite, httpx, pydantic, structlog, pytest.

**Spec:** `docs/superpowers/specs/2026-12-04-analytics-insights-design.md`, seções "Fontes de dados", "Mudanças do YouTube que afetam comparação", "Projeto 4" e "Testes e aceite".

## Global Constraints

- **Nada síncrono com o YouTube numa rota de leitura.** A coleta roda em tarefa de fundo pelo `leitura()` (`repositories/observacoes_canal.py`); abrir uma tela agenda a coleta e devolve o que já está guardado.
- **Registro nunca derruba a ação.** Falha de um vídeo deixa só ele pendente; erro de autenticação, cota ou API desativada interrompe a coleta e vira um estado que `leitura()` já devolve (`reconectar`, `api_desativada`, `falha_temporaria`).
- **Migrações lineares:** `LATEST_SCHEMA_VERSION` 18 → 19.
- **Teto e prazo:** `FORGE_METRICAS_MAX_VIDEOS_POR_COLETA` (padrão 30) e um prazo de relógio por coleta; o que fica de fora entra na próxima.
- **Os números do canal** (indicadores e série diária de Vídeos e insights) continuam vindo das consultas de canal em cache por período (`leituras_canal`), nunca da soma das linhas por vídeo.
- **`views` é o padrão;** `views_engajadas` fica ao lado (mudanças de contagem de 31/03/2025, 27/08/2026 e 16/11/2026).
- **Retenção na abertura:** 30 s no longo, 3 s no Short; nula sem duração ou sem curva; valor guardado como veio (pode passar de 1 no Short).
- **Taxas por mil views** só com 100 views ou mais na janela; abaixo disso, nulas.
- **Testes sem rede:** Analytics, Data API e Reporting API falsos. Nunca abrir o banco de produção em teste.
- **Convenções:** nomes de domínio em português, `structlog` chave=valor, nenhum f-string em log.

## Fatos medidos na consulta real (2026-12-05)

Consulta só de leitura no canal, autorizada pelo criador, num Short de 25/11 (97 views) e no canal:

- As dez métricas vêm numa consulta só, com `dimensions=day` e sem dimensão: `views`, `engagedViews`, `estimatedMinutesWatched`, `averageViewDuration` (INTEGER), `averageViewPercentage` (FLOAT), `likes`, `comments`, `shares`, `subscribersGained`, `subscribersLost` (todas INTEGER, `subscribersLost` positivo).
- Dia sem view não vem na resposta: 2 linhas para 8 dias pedidos. "Dia ausente vale zero dentro do intervalo lido" confirmado.
- `insightTrafficSourceType` é STRING; vieram `NO_LINK_OTHER`, `YT_SEARCH`, `YT_OTHER_PAGE`, `SHORTS`.
- Retenção: `elapsedVideoTimeRatio` FLOAT de 0,01 a 1,00 (100 linhas); `audienceWatchRatio` acima de 1 no Short (1,36); `relativeRetentionPerformance` FLOAT entre 0 e 1, presente.
- O cliente atual (`services/youtube_analytics.py`) rejeita métrica fora de `UNIDADES` e dimensão fora de `DIMENSOES`; aceita uma dimensão por consulta e não tem nova tentativa.
- **Reporting API (mesmo dia):** `GET /v1/reportTypes` e `GET /v1/jobs` responderam 403 `PERMISSION_DENIED` com `details[].reason = "SERVICE_DISABLED"` (serviço `youtubereporting.googleapis.com` desativado no projeto Google Cloud do Studio); a lista `errors[]` veio vazia, então o motivo só aparece em `details`. Nenhum job foi criado. A Tarefa 7 espera o criador ativar a API no console; até lá, impressões e CTR ficam nulos.

## Decisões deste plano

1. **Dia do Analytics no fuso `America/Los_Angeles`** (o mesmo de `insights_canal.FUSO` e das janelas): "hoje menos 3 dias" e a data de publicação contam nesse fuso.
2. **Uma consulta diária por vídeo pede as dez métricas;** `averageViewDuration` e `averageViewPercentage` por dia podem vir zerados em dia de pouco tráfego e são guardados como vieram. Se a consulta diária responder 400, ela é repetida sem essas duas, que ficam nulas.
3. **Retenção e tráfego:** uma consulta cada, da publicação até hoje menos 3, relidas uma vez por semana enquanto o vídeo tem menos de 35 dias; depois ficam como estão. A retenção relativa vem na mesma consulta da curva; se a consulta com ela responder 400, a curva é lida sem ela (`relativa` nula).
4. **Formato e duração de todo vídeo do catálogo** vêm de `videos.list` (`mente_canal_formatos_video`), inclusive dos vídeos de execução; o formato do snapshot da execução continua vencendo o dela onde já vencia.
5. **Ordem da coleta, uma chave só:** primeiro os vídeos nunca coletados, depois os de coleta mais antiga (`coletado_em`); no empate, vídeos de execução antes dos outros; no empate, o mais novo antes. Vídeo sem nada a ler (intervalo vazio e retenção e tráfego em dia) não ocupa o teto. Assim, com teto 30 e 40 vídeos, a segunda coleta cobre os 10 que ficaram de fora.
6. **A coleta guarda o que leu mesmo quando o prazo vence no meio:** cada vídeo é gravado na sua própria transação curta, logo depois de lido.
7. **Janela relida uma vez:** janela `analytics` gravada sem as colunas novas (`views_engajadas` nula) é candidata de novo, uma vez; depois de relida, não volta a ser. Janelas nunca lidas vêm antes das que esperam releitura, para o teto de 20 não ser gasto relendo o passado.
8. **Nomes das origens de tráfego em português** em `domain/metricas_video.py` (`ROTULO_ORIGEM`), com o código cru como reserva para origem desconhecida.
9. **Reporting API:** o job do relatório `channel_reach_basic_a1` é criado uma vez por canal e guardado (`reporting_jobs`); a ingestão baixa os relatórios novos, lê `impressions` e `impressions_ctr` (os nomes vêm da documentação e são conferidos no primeiro arquivo real; coluna diferente vira log e a ingestão para sem gravar) e preenche `impressoes`/`ctr` de `metricas_video_dia`. O primeiro relatório pode levar até 48 h: o teste ao vivo cria o job e registra quando o primeiro arquivo aparecer; até lá as colunas ficam nulas e vale o campo manual de `desempenho.json`.

## Review Focus

1. Vídeo sem nenhuma linha diária (sem views no período): a coleta grava zero nos dias lidos, marca `dias_lidos_ate` e não fica pendente para sempre (Tarefa 4).
2. Erro de autenticação no meio da coleta: para, devolve `reconectar`, e o que já foi gravado continua (Tarefa 4).
3. Vídeo publicado há menos de 3 dias: nenhuma consulta diária (intervalo vazio), sem erro (Tarefa 4).
4. Short com proporção de retenção acima de 1: guardada como veio; a abertura em 3 s calculada da curva (Tarefa 2).
5. Janela com menos de 100 views: taxas por mil nulas, não zero (Tarefa 2).

---

### Task 1: Cliente do Analytics e esquema v19

**Files:**
- Modify: `src/forge/services/youtube_analytics.py`, `src/forge/repositories/migrations.py`, `src/forge/repositories/schema.py` (tabelas e índices conhecidos)
- Create: `src/forge/repositories/metricas_video.py`
- Test: `tests/services/test_youtube_analytics.py` (ou o teste de contrato existente em `tests/services/test_insights_canal.py`), `tests/repositories/test_metricas_video.py`, `tests/repositories/test_schema.py`

**Interfaces:**
- Produces: `UNIDADES` ganha `engagedViews` → `("views_engajadas", "visualizações")`, `likes` → `("curtidas", "curtidas")`, `comments` → `("comentarios", "comentários")`, `shares` → `("compartilhamentos", "compartilhamentos")`, `subscribersGained` → `("inscritos_ganhos", "inscritos")`, `subscribersLost` → `("inscritos_perdidos", "inscritos")`, `relativeRetentionPerformance` → `("relativa", "proporção")`; `DIMENSOES` ganha `insightTrafficSourceType` → `"origem"`. Tabelas v19:

```sql
CREATE TABLE metricas_video_dia (
  canal_id TEXT NOT NULL, video_id TEXT NOT NULL, dia TEXT NOT NULL,
  views INTEGER, views_engajadas INTEGER, minutos INTEGER, duracao_media_s INTEGER, percentual_assistido REAL,
  curtidas INTEGER, comentarios INTEGER, compartilhamentos INTEGER, inscritos_ganhos INTEGER, inscritos_perdidos INTEGER,
  impressoes INTEGER, ctr REAL, lido_em TEXT NOT NULL, PRIMARY KEY (canal_id, video_id, dia));
CREATE TABLE retencao_video (canal_id TEXT NOT NULL, video_id TEXT NOT NULL, ponto INTEGER NOT NULL CHECK(ponto BETWEEN 1 AND 100),
  proporcao REAL, relativa REAL, lido_em TEXT NOT NULL, PRIMARY KEY (canal_id, video_id, ponto));
CREATE TABLE trafego_video (canal_id TEXT NOT NULL, video_id TEXT NOT NULL, origem TEXT NOT NULL,
  views INTEGER, minutos INTEGER, inicio TEXT NOT NULL, fim TEXT NOT NULL, lido_em TEXT NOT NULL, PRIMARY KEY (canal_id, video_id, origem));
CREATE TABLE videos_coleta (canal_id TEXT NOT NULL, video_id TEXT NOT NULL, dias_lidos_ate TEXT, retencao_abertura REAL,
  retencao_lida_em TEXT, trafego_lido_em TEXT, coletado_em TEXT, PRIMARY KEY (canal_id, video_id));
CREATE TABLE reporting_jobs (canal_id TEXT PRIMARY KEY, job_id TEXT NOT NULL, tipo TEXT NOT NULL,
  criado_em TEXT NOT NULL, ultimo_relatorio TEXT);
-- mente_canal_janelas ganha: views_engajadas, minutos, duracao_media_s, curtidas, comentarios, compartilhamentos,
--   inscritos_ganhos, inscritos_perdidos (INTEGER), todas nulas por padrão
```

```python
# repositories/metricas_video.py
class MetricasVideoRepository:
    def __init__(self, db: Database) -> None
    def gravar_dias(self, conn, canal_id: str, video_id: str, linhas: list[dict], lido_em: datetime) -> None   # UPSERT por dia
    def gravar_retencao(self, conn, canal_id, video_id, pontos: list[dict], lido_em) -> None                  # substitui as 100 linhas
    def gravar_trafego(self, conn, canal_id, video_id, origens: list[dict], inicio: date, fim: date, lido_em) -> None  # substitui
    def coleta(self, canal_id: str) -> dict[str, dict]                                                            # video_id -> linha de videos_coleta
    def marcar_coleta(self, conn, canal_id, video_id, **campos) -> None                                           # UPSERT parcial
    def dias(self, canal_id, video_id, inicio: date | None = None, fim: date | None = None) -> list[dict]
    def retencao(self, canal_id, video_id) -> list[dict]
    def trafego(self, canal_id, video_id) -> list[dict]
```

- [ ] **Step 1: Testes que falham** — o teste de contrato do cliente (o que usa `httpx.MockTransport`) com a resposta real de 2026-12-05 (colunas e tipos acima): as dez métricas por dia viram dicts com os nomes da coluna `UNIDADES`; a consulta de tráfego devolve `origem`; a retenção devolve `posicao`, `proporcao` e `relativa`. Repositório: gravar e ler dias (UPSERT não duplica), retenção substituída, tráfego substituído, `marcar_coleta` parcial preserva os outros campos. Esquema: versão 19 e as tabelas novas.
- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar (migração no padrão de `_upgrade_v17_to_v18`; os testes de rebaixamento que recriam o esquema derrubam as tabelas novas).
- [ ] **Step 4:** Passa; `uv run pytest -q` sem falha nova.
- [ ] **Step 5: Commit** `feat: metricas por video no banco (v19) e cliente do analytics ampliado`

---

### Task 2: Derivados puros

**Files:**
- Create: `src/forge/domain/metricas_video.py`
- Test: `tests/domain/test_metricas_video.py`

**Interfaces:**
- Produces:

```python
ABERTURA_SEGUNDOS = {"longo": 30, "short": 3}
PISO_VIEWS_TAXA = 100
ROTULO_ORIGEM: dict[str, str]          # YT_SEARCH "Busca do YouTube", SHORTS "Feed de Shorts", SUGGESTED_VIDEO "Vídeos sugeridos",
                                        # BROWSE "Página inicial e inscrições", YT_OTHER_PAGE "Outras páginas do YouTube",
                                        # EXT_URL "Sites externos", NO_LINK_OTHER "Direto ou desconhecido", PLAYLIST "Playlists",
                                        # YT_CHANNEL "Página do canal", NOTIFICATION "Notificações", END_SCREEN "Tela final",
                                        # HASHTAGS "Hashtags", SOUND_PAGE "Página de som", ANNOTATION "Anotações",
                                        # SUBSCRIBER "Inscritos", ADVERTISING "Anúncios", CAMPAIGN_CARD "Cards de campanha",
                                        # LIVE_REDIRECT "Redirecionamento de live", RELATED_VIDEO "Vídeos relacionados"
def rotulo_origem(codigo: str) -> str                      # o código cru quando desconhecido
def retencao_abertura(curva: Sequence[tuple[float, float]], duracao_s: float | None, formato: str) -> float | None
    # interpolação linear da proporção no ponto segundos/duracao_s; antes do primeiro ponto usa o primeiro; None sem duração ou sem curva
def taxa_por_mil(valor: int | None, views: int | None, piso: int = PISO_VIEWS_TAXA) -> float | None
def linhas_diarias(linhas: Sequence[dict], inicio: date, fim: date) -> list[dict]
    # um dict por dia de inicio a fim; dia sem linha vale zero nas contagens e None nas médias (duracao_media, percentual_assistido)
def intervalo_de_leitura(publicado: date, dias_lidos_ate: date | None, hoje: date, atraso: int = 3) -> tuple[date, date] | None
    # de: publicado na primeira coleta, senão dias_lidos_ate - 3 (não antes de publicado); até: hoje - atraso; None quando de > até
```

- [ ] **Step 1: Testes que falham** — retenção na abertura: longo de 600 s com a curva real interpolada em 0,05; Short de 30 s em 0,10; curva vazia ou duração nula → None; proporção acima de 1 guardada como vem. Taxa por mil: 99 views → None; 1000 views e 3 comentários → 3,0; views nula → None. Linhas diárias: 2 linhas em 8 dias → 8 dicts, 6 com zero e médias None. Intervalo: primeira coleta, coleta seguinte (relê 3 dias), publicado há 2 dias → None. Rótulos: os quatro códigos reais e um desconhecido.
- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar (sem I/O).
- [ ] **Step 4:** Passa.
- [ ] **Step 5: Commit** `feat: derivados das metricas por video`

---

### Task 3: Formato e duração de todo vídeo do catálogo

**Files:**
- Modify: `src/forge/services/mente_canal_experimentos.py` (`_completar_formatos`)
- Test: `tests/services/test_mente_canal_experimentos.py`

**Interfaces:**
- Produces: `_completar_formatos` cobre todo vídeo do catálogo sem linha em `mente_canal_formatos_video`, inclusive os de execução (decisão 4); a leitura de formato dos vídeos de execução para o placar continua vindo do snapshot.

- [ ] **Step 1: Testes que falham** — um vídeo de execução sem linha de formato passa a ser pedido a `videos(...)` e ganha linha; o placar desse vídeo continua usando o formato do snapshot; os testes de `placar()` existentes continuam passando sem mudança.
- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Passa.
- [ ] **Step 5: Commit** `feat: formato e duracao de todo video do catalogo`

---

### Task 4: A coleta

**Files:**
- Create: `src/forge/services/coleta_metricas.py`
- Modify: `src/forge/infrastructure/config.py` (`metricas_max_videos_por_coleta: int = 30`, `metricas_prazo_s: float = 120`)
- Test: `tests/services/test_coleta_metricas.py`

**Interfaces:**
- Consumes: Tarefas 1 e 2; `_FATAIS` e o `catalogo` de `mente_canal_experimentos`; `formato_da_run`.
- Produces:

```python
class FonteMetricas(Protocol):
    def catalogo(self) -> list[dict]                       # video_id, publicado_em, run_id (de catalogo_canal)
    def consultar(self, canal, inicio, fim, metricas, *, dimensao=None, video=None) -> list[dict]   # o YouTubeAnalytics
def fonte_real(ctx: ContextoCanal) -> FonteMetricas
def coletar(db: Database, settings, canal: str, fonte: FonteMetricas, *, agora: Callable[[], datetime] = ...,
            relogio: Callable[[], float] = time.monotonic) -> dict    # {"videos", "dias", "retencoes", "trafegos", "pendentes", "falhas"}
```

Regras (spec e decisões 1, 2, 3, 5, 6): para cada vídeo na ordem da decisão 5, até o teto e enquanto o prazo não vence: intervalo diário de `intervalo_de_leitura`; consulta com as dez métricas e `dimensao="day"` (400 → repete sem as duas médias); `linhas_diarias` preenche os zeros; grava os dias e `dias_lidos_ate` numa transação curta. Retenção e tráfego quando nunca lidos ou lidos há 7 dias ou mais e o vídeo tem menos de 35 dias; a retenção na abertura é recalculada com a duração e o formato de `mente_canal_formatos_video` (ou do snapshot da execução) e gravada em `videos_coleta`. Falha de um vídeo (`YouTubeError` não fatal, `ValueError`, rede) loga `metricas_video_falhou` e conta em `falhas`; `_FATAIS` propagam.

- [ ] **Step 1: Testes que falham** (Analytics falso que registra cada consulta)

```python
def test_primeira_coleta_le_da_publicacao_ate_hoje_menos_3(db, settings): ...
def test_coleta_seguinte_rele_so_os_ultimos_3_dias(db, settings): ...
def test_dia_ausente_vira_zero(db, settings): ...
def test_400_na_diaria_repete_sem_as_medias(db, settings): ...
def test_teto_e_ordem(db, settings): ...                 # 40 vídeos, teto 30: nunca coletados primeiro, execuções antes no empate; 10 pendentes
def test_segunda_coleta_cobre_os_que_ficaram_de_fora(db, settings): ...   # mesma cena, segunda coleta lê os 10 restantes
def test_video_sem_nada_a_ler_nao_ocupa_o_teto(db, settings): ...
def test_prazo_vencido_para_e_guarda_o_que_leu(db, settings): ...
def test_falha_de_um_video_nao_para_a_coleta(db, settings): ...
def test_erro_de_autenticacao_para_e_propaga(db, settings): ...
def test_publicado_ha_2_dias_nao_consulta(db, settings): ...
def test_retencao_e_trafego_semanais_ate_35_dias(db, settings): ...
def test_retencao_na_abertura_do_short_em_3_segundos(db, settings): ...
```

- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Passa; `uv run pytest -q` sem falha nova.
- [ ] **Step 5: Commit** `feat: coleta de metricas por video`

---

### Task 5: Disparo da coleta pelas telas

**Files:**
- Modify: `src/forge/services/catalogo_canal.py` (`ContextoCanal.metricas()` com `leitura(tipo="metricas")`), `src/forge/api/routes/insights.py`, `src/forge/api/routes/fluxos.py`, `src/forge/api/routes/mente_canal_experimentos.py`, `src/forge/services/mente_canal_ferramentas.py` (`atualizar_placar`)
- Test: `tests/api/test_insights.py`, `tests/api/test_fluxos.py`, `tests/api/test_mente_canal_experimentos.py`, `tests/services/test_mente_canal_ferramentas.py`

**Interfaces:**
- Produces: `ContextoCanal.metricas(forcar: bool = False) -> tuple[str, str | None]` (estado e data da última coleta, como `catalogo()`), que agenda `coletar(...)` em fundo pelo `leitura()` com o tipo `"metricas"` (validade de 1 dia, a do mecanismo). `GET /resumo` e `GET /videos/{id}` de Vídeos e insights e `GET /fluxos/analise` agendam a coleta; na rota de Fluxos o agendamento fica **só na rota** (`analise_do_canal` e a ferramenta da Mente continuam sem tocar o YouTube), e só quando a credencial do canal tem os escopos de leitura e Analytics. `POST /sincronizacoes` força; `POST /experimentos/atualizar` passa a receber `BackgroundTasks` e também agenda a coleta. A ferramenta `atualizar_placar` roda a coleta depois das janelas, conferindo o `Orcamento` da sessão entre um vídeo e outro (parada por orçamento esgotado conta como prazo vencido). A resposta de cada rota leva `coleta_metricas: {estado, lida_em}`.
- O teste do Projeto 3 `tests/api/test_fluxos.py::test_nao_chama_o_youtube` (que faz `ContextoCanal.__init__` falhar) muda: com credencial sem escopos, a rota não constrói `ContextoCanal`; com escopos, a rota agenda a tarefa e a requisição não chama o Analytics. Antes de escrever, leia como `tests/api/test_insights.py` separa a requisição da tarefa de fundo (o `TestClient` roda as tarefas de fundo antes de devolver a resposta) e use o mesmo recurso — por exemplo, um agendador falso que só guarda a função — para provar que a requisição não espera o YouTube.

- [ ] **Step 1: Testes que falham** — abrir Vídeos e insights e Fluxos agenda uma coleta e responde com o estado guardado sem chamar o Analytics na requisição; `POST /sincronizacoes` força; `POST /experimentos/atualizar` agenda a coleta; `atualizar_placar` para a coleta quando o orçamento esgota; o teste do Projeto 3 ajustado como acima.
- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Passa; `uv run pytest -q` sem falha nova.
- [ ] **Step 5: Commit** `feat: coleta de metricas disparada pelas telas`

---

### Task 5b: Janelas D+7/D+28 com todas as métricas

**Files:**
- Modify: `src/forge/services/mente_canal_experimentos.py` (`_FonteReal.janela`, `atualizar_janelas`), `src/forge/repositories/mente_canal_experimentos.py` (`salvar_janela`)
- Test: `tests/services/test_mente_canal_experimentos.py`

**Interfaces:**
- Produces (decisão 7): `_FonteReal.janela` pede as dez métricas numa consulta de total; 400 → repete sem `averageViewDuration` e `averageViewPercentage` (nulas); `salvar_janela` grava as colunas novas; candidatas: nunca lidas primeiro, depois janelas `analytics` com `views_engajadas` nula, uma vez.

- [ ] **Step 1: Testes que falham** — janela lida grava as dez métricas; janela antiga sem as colunas novas é relida uma vez e depois não; nunca lidas vêm antes das releituras no teto; 400 grava sem as duas médias; o teste `test_fonte_real_sem_linha_de_total_grava_zero_views` ajustado ao dicionário novo (as métricas novas também zero); `placar()` inalterado.
- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Passa.
- [ ] **Step 5: Commit** `feat: janelas com todas as metricas`

---

### Task 6: Números do canal com as métricas novas

**Files:**
- Modify: `src/forge/services/insights_canal.py` (`atividade`, `resumo`)
- Test: `tests/services/test_insights_canal.py`, `tests/api/test_insights.py`

**Interfaces:**
- Produces: as consultas de canal por período (total e série diária) pedem também `engagedViews`, `likes`, `comments`, `subscribersGained` e `subscribersLost`; o resumo ganha esses totais e a série diária essas colunas, com as mesmas observações (`medida`, `unidade`, `origem`, `cobertura`) que views e minutos já têm. Nada muda na tela neste projeto (o Projeto 5 desenha); o formato atual da resposta continua válido (chaves novas só se somam).

- [ ] **Step 1: Testes que falham** — o resumo traz os totais novos e a série diária as colunas novas; um relatório antigo em cache sem as chaves novas continua lido sem erro.
- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Passa.
- [ ] **Step 5: Commit** `feat: numeros do canal com inscritos, comentarios e curtidas`

---

### Task 7: Reporting API (impressões e taxa de cliques)

**Files:**
- Create: `src/forge/services/reporting_api.py`
- Modify: `src/forge/services/coleta_metricas.py` (chama a ingestão no fim da coleta, sem derrubá-la)
- Test: `tests/services/test_reporting_api.py`

**Interfaces:**
- Produces:

```python
TIPO_ALCANCE = "channel_reach_basic_a1"
class ReportingApi:
    def __init__(self, token: Callable[[], str], *, client: httpx.Client | None = None) -> None
    def tipos(self) -> list[str]
    def criar_job(self, tipo: str, nome: str) -> str                           # job id
    def jobs(self) -> list[dict]
    def relatorios(self, job_id: str, desde: datetime | None = None) -> list[dict]   # id, startTime, endTime, downloadUrl, createTime
    def baixar(self, url: str) -> str                                           # CSV
def garantir_job(db, canal: str, api: ReportingApi, agora) -> str               # cria uma vez e guarda em reporting_jobs; reaproveita job existente do mesmo tipo
def ingerir_alcance(db, canal: str, api: ReportingApi, agora) -> dict            # {"relatorios", "linhas", "estado"}
```

Base `https://youtubereporting.googleapis.com/v1`. O CSV do alcance traz por linha a data, o vídeo e as colunas de impressões e taxa de cliques; a ingestão confere os nomes das colunas no cabeçalho (`impressions`, `impressions_ctr` pela documentação) e, se não baterem, loga `reporting_colunas_inesperadas` com o cabeçalho e não grava. Linhas de vídeos fora do catálogo do canal são ignoradas. Erro de escopo ou API desativada vira estado (`sem_autorizacao`, `api_desativada`), nunca exceção para a coleta. API desativada é reconhecida também por `error.details[].reason == "SERVICE_DISABLED"` (forma real medida: a lista `errors[]` vem vazia). **Esta tarefa só é despachada depois que o criador ativar a YouTube Reporting API no projeto Google Cloud;** os endpoints e as colunas do CSV são conferidos ao vivo antes de escrever o brief.

- [ ] **Step 1: Testes que falham** (HTTP falso com `httpx.MockTransport`): `garantir_job` cria uma vez e reaproveita; job já existente do mesmo tipo na conta é reaproveitado sem criar outro; ingestão grava impressões e CTR por dia e vídeo; cabeçalho diferente não grava e loga; escopo recusado vira `sem_autorizacao`; relatório já ingerido não é baixado de novo (`ultimo_relatorio`).
- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Passa.
- [ ] **Step 5: Commit** `feat: impressoes e taxa de cliques pela reporting api`

**Teste ao vivo de quem conduz o plano (autorizado pelo criador em 2026-12-05):** com a credencial do canal (cópia do arquivo de token), listar os tipos de relatório e criar o job `channel_reach_basic_a1` com `garantir_job` sobre uma cópia do banco, guardando o id do job (o job fica na conta do criador; a produção passa a reaproveitá-lo pela regra de `garantir_job`, que procura job existente do mesmo tipo antes de criar). Registrar se o escopo basta, quando o primeiro relatório aparece (pode levar até 48 h) e quanto passado ele cobre; a ingestão real roda quando houver arquivo. O id do job e as respostas vão para o fim deste plano.

---

### Task 8: Documentação e portões finais

**Files:**
- Modify: `CLAUDE.md`

- [ ] **Step 1:** Em `CLAUDE.md`, subseção `### Histórico de métricas por vídeo` depois de "Análise por fluxo (produção)", escrita a partir do código: as tabelas v19, a coleta (disparo, ordem, teto, prazo, intervalos, retenção e tráfego semanais, estados), os derivados, as janelas ampliadas e relidas uma vez, os números do canal, a Reporting API e o job, e os fatos medidos na consulta real. Atualize a seção da Fase 3 da Mente (janelas com as métricas novas).
- [ ] **Step 2:** `uv run pytest -q` — só a falha antiga conhecida.
- [ ] **Step 3: Commit** `docs: historico de metricas por video`

---

### Aceite de quem conduz o plano

Sobre uma cópia do banco de produção, com a credencial do canal numa **cópia** do arquivo de token — na cópia do banco, `acesso_canais.credencial` passa a apontar para a cópia do token, para nenhuma renovação gravar no arquivo da produção — e o cliente OAuth do Studio passado por variável de ambiente (a worktree não tem `.env`); a consulta real de leitura foi autorizada pelo criador em 2026-12-05; agendador da Mente desligado: rodar uma coleta com teto pequeno, conferir dias, retenção, tráfego e abertura de um longo e de um Short contra o YouTube Studio quando possível (ou contra a consulta direta), conferir que abrir Vídeos e insights e Fluxos não espera o YouTube, e registrar a cota gasta. Apagar a cópia do token e do banco ao terminar.

---

## Registro da execução (2026-12-05)

Tarefas 1, 2, 3, 4, 5, 5b, 6 e 8 feitas (commits `4266b20`..`80d1208`); **Tarefa 7 não feita**: a YouTube Reporting API segue desativada no projeto Google Cloud do Studio, e o job `channel_reach_basic_a1` espera o criador ativá-la. Impressões e CTR ficam nulos até lá.

### Decisões tomadas na execução

1. `gravar_dias` regrava com `COALESCE(excluded.col, col)`: uma releitura parcial (a reserva de 400 sem as médias) não apaga o que já foi lido. `gravar_retencao`/`gravar_trafego` com lista vazia não fazem nada.
2. A primeira leitura de retenção e tráfego não tem limite de idade; os 35 dias só limitam a releitura semanal (a primeira versão aplicava o limite também à primeira leitura, e o catálogo antigo nunca teria curva).
3. `coletar` ganhou `parar` (o `Orcamento` da sessão em `atualizar_placar`), tratado como prazo vencido. `pendentes > 0` é o normal com catálogo maior que o teto; ninguém repete a coleta até zerar.
4. As telas só agendam a coleta com os escopos de leitura e Analytics; `bloqueio_da_coleta` deixa a rota de Fluxos sem montar o `ContextoCanal` quando não há o que coletar. O helper `coleta()` das rotas trata `sqlite3.Error` (trava do worker) como `falha_temporaria`, para a página nunca cair por causa do agendamento.
5. Em `atualizar_placar`, erro fatal da coleta vira `RecusaRegra` (`reconectar`, `cota_youtube`, `youtube_erro`); erro inesperado só vira log, com as janelas já gravadas.
6. As cinco métricas novas do canal saem em `observacoes_metricas`, chave que o painel não desenha: `observacoes` segue só com views e minutos, e a tela não muda neste projeto.
7. `salvar_janela` mantém `percentual_assistido` e `duracao_media_s` gravados quando a releitura de uma janela `analytics` volta sem eles (400); sobre uma janela manual, o Analytics substitui tudo.
8. Vídeo que falha ganha `coletado_em` e vai para o fim da fila; a captura por vídeo inclui `KeyError`, `TypeError` e `sqlite3.IntegrityError`.
9. A abertura nula porque a duração chegou depois da curva é recalculada da curva guardada, sem chamar a API.
10. Achado do aceite: `likes` por dia é saldo e vem −1 quando uma curtida é retirada. O cliente aceitava só valores ≥ 0, e dois vídeos falhavam em toda coleta; agora `likes` e `comments` (`SALDO`) aceitam negativo, as outras métricas não.

### Pendências (para o Projeto 5 ou depois)

- A coleta disparada pelas telas não busca duração e formato; só `atualizar_janelas` (botão "Atualizar números" ou a Mente) os busca. Sem isso a abertura fica nula. O Projeto 5, que desenha a abertura, decide se a coleta passa a completar os formatos.
- Tarefa 7 (Reporting API). O criador ativou a API em 2026-12-05; no mesmo dia, com a cópia do token, `GET /v1/reportTypes` respondeu 200 com 20 tipos (inclusive `channel_reach_basic_a1` e `channel_reach_combined_a1`), `GET /v1/jobs` veio vazio e o job foi criado: id `a94d1790-31aa-40df-87d8-3463fea62453`, tipo `channel_reach_basic_a1`, nome `forge-alcance`, criado em 2026-12-05T19:08:27Z. O brief e a ingestão esperam o primeiro relatório (até 48 h), para conferir as colunas do CSV ao vivo; `garantir_job` deve reaproveitar este job.
- Com teto de 30 por dia e catálogo de 55 vídeos, cada vídeo é relido a cada 2 dias; reavaliar prioridade para vídeos novos no Projeto 5.
- Menores deixados: `_completar_abertura` relê a curva guardada a cada coleta enquanto não consegue valor; a Mente chama `coletar` sem passar pelo `leitura()` (pode sobrepor uma coleta das telas); a rota de Fluxos lê o catálogo antes de agendar sua renovação; a reserva de 400 numa janela só tira as duas médias.

### Aceite (2026-12-05)

Cópia do banco de produção (backup somente leitura) e cópia do token, com `acesso_canais.credencial` da cópia apontando para a cópia do token; API da worktree na porta 8775, agendador da Mente desligado, sem worker. Cópias apagadas ao fim.

- Telas: `GET /api/canais/{canal}/resumo` respondeu em 0,03 s e `GET .../fluxos/analise` em 1,08 s (cálculo frio do P3), as duas com `coleta_metricas: sincronizando` e a coleta rodando em fundo; `POST .../mente/experimentos/atualizar` levou 21 s (janelas síncronas com prazo de 20 s, como antes).
- Coleta das telas: 28 vídeos, 12.572 dias, 12 curvas, 28 tráfegos, 22 pendentes, 2 falhas (as duas da curtida negativa; depois da correção, os dois vídeos coletaram ~600 dias cada, com o −1 gravado).
- Conferência contra consulta direta no mesmo período: longo `EXE3AUjKywQ` e Short `diKwcK18aNQ` com views, views engajadas, curtidas e inscritos iguais; minutos 1 a 2 abaixo (soma de minutos inteiros por dia contra o total). Abertura 0,392 no longo (30 s de 700 s) e 1,220 no Short (3 s de 59 s), coerentes com a curva guardada. Origens com nome em português.
- Formatos: 57 depois de "Atualizar números"; 17 de 87 janelas já com as métricas novas depois de uma chamada (teto 20).
- Cota: só leitura no Analytics (cerca de 150 consultas, incluindo as diretas de conferência) e cerca de 2 unidades da Data API (`videos.list` dos formatos). Nada foi escrito no YouTube.
- Não conferido: comparação contra a tela do YouTube Studio (feita contra a consulta direta) e leitor de tela (o painel não mudou).

### Tarefa 7 (2026-12-07)

Feita depois do primeiro relatório. Em 2026-12-07 o job `a94d1790-31aa-40df-87d8-3463fea62453` já tinha 31 relatórios diários (2026-11-05 a 2026-12-05): o Google preencheu os 30 dias anteriores à criação, e cada arquivo sai 1 a 2 dias depois do dia que cobre. O cabeçalho real é `date,channel_id,video_id,video_thumbnail_impressions,video_thumbnail_impressions_ctr` (não `impressions`/`impressions_ctr`, como a documentação sugeria); o dia vem `AAAAMMDD`, o CTR é fração de 0 a 1, uma linha por vídeo e dia, e vídeo sem impressão não aparece. O escopo `yt-analytics.readonly` basta.

- `src/forge/services/reporting_api.py`: `ReportingApi` (tipos, jobs, criar job, relatórios com `createdAfter` e paginação, download), `garantir_job` e `ingerir_alcance`, como no brief, com as colunas medidas.
- `coletar` ganhou `alcance=`; só a coleta das telas (`ContextoCanal.metricas`) o passa. `atualizar_placar` da Mente não ingere.
- Decisões: dia sem linha no relatório fica nulo (não se gravam zeros para todo vídeo do catálogo); dia repetido no mesmo arquivo soma e pondera o CTR; valor inválido recusa o arquivo inteiro; job apagado na conta (404) é esquecido para a próxima coleta.
- Ao vivo, numa cópia do banco de produção com cópia do token: o job existente foi reaproveitado, 31 relatórios e 221 linhas gravadas (4 linhas de 3 vídeos fora do catálogo ignoradas), 10.195 impressões; a segunda rodada não baixou nada; o histórico da página do vídeo saiu idêntico antes e depois em 45 vídeos e três períodos. Cópias apagadas.
- Pendente: nenhuma tela nem ferramenta mostra impressões e CTR ainda.
