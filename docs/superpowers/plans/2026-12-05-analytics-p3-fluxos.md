# Análise por fluxo, lado produção (Projeto 3) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Uma tela Fluxos e uma ferramenta da Mente que comparam os fluxos de geração na produção (rodadas de revisão, falhas, tempo por etapa, tokens, notas do revisor) e, com honestidade sobre a amostra, no público (views D+7), cada vídeo visível como ponto.

**Architecture:** Um resumo por execução em estado final (tabela `producao_runs`, v18) é calculado na leitura a partir dos arquivos da pasta da execução, dos eventos e das chamadas registradas, e recalculado quando a execução termina de novo. Uma agregação pura agrupa por (fluxo, versão, formato). Uma rota só de banco e arquivos monta a análise com os filtros da tela, reaproveitando `calcular_placar` para o bloco de público. O painel desenha com a base de gráficos do Projeto 1.

**Tech Stack:** Python 3.12, FastAPI, SQLite, pydantic, structlog, pytest; Next.js 16, React 19, TypeScript, vitest + jsdom.

**Spec:** `docs/superpowers/specs/2026-12-04-analytics-insights-design.md`, seção "Projeto 3" (e "Testes e aceite"). Telas-modelo: `docs/superpowers/specs/2026-12-04-analytics-insights/tela-fluxos.html`. Onde spec e tela-modelo discordam, vence a spec.

## Global Constraints

- **Nada síncrono com o YouTube numa rota de leitura.** A rota da análise e a ferramenta leem só o banco e as pastas das execuções; nenhuma chamada à Data API ou ao Analytics.
- **Registro nunca derruba a ação.** Falha ao calcular ou gravar um resumo vira log estruturado e a execução fica fora da análise; a rota responde com o resto.
- **Migrações lineares.** `LATEST_SCHEMA_VERSION` passa de 17 para 18; `producao_runs` sobe na v18.
- **A Mente lê pouco.** A ferramenta nova devolve formato compacto, passa por `LIMITE_SAIDA`, sem instruções de fluxo nem listas de execuções.
- **Amostra sempre visível:** todo agregado leva `n`; mediana desenhada só com 3 ou mais pontos; confiança limitada por código (`limitar_confianca`).
- **Longo e Short nunca na mesma escala:** o filtro de formato escolhe um, e toda resposta da rota é de um formato só.
- **Custo em dólar não entra:** tokens e tempo.
- **Os filtros valem para a tela inteira** (formato, período pela data de criação da execução no fuso `mente_canal_fuso`, autor); a mediana do canal de referência é a de todos os vídeos do formato. Sem filtro de período e de autor, os números de público batem com os da aba Experimentos.
- **Testes sem rede e com modelo falso.** Nunca abrir o banco de produção nem `C:/dev/forge-videos/output/runs` em teste.
- **Convenções:** nomes de domínio em português, `structlog` chave=valor, nenhum f-string em log.
- **Painel:** Next 16 (`web/AGENTS.md`); dentro de `web/components/graficos/` só imports relativos (o `@/` não resolve no vitest ali); texto nunca na cor da série; toda marca com tabela gêmea.

## Decisões deste plano

1. **Rótulos reais das notas do revisor:** são 132 notas em 14 rótulos literais (a spec contou 128 em 13). A normalização da spec vale como está; "duração" não é dimensão reconhecida (em "canal / duração" conta só `canal`). Custo se errada: uma dimensão a menos.
2. **`secao` da nota** vem só de `chamadas/*-roteiro-review.json` (`estruturado.notas[].secao`, lido com `ler_chamada`, porque `listar_chamadas` tira `estruturado`). A k-ésima chamada de revisão (pela ordem do número do arquivo de chamada) casa com o k-ésimo `04-review-rN.md` (pela ordem de N), e a seção só é aceita quando as duas listas de notas têm o mesmo tamanho e os rótulos de dimensão batem posição a posição; senão `secao` é nula. Os arquivos de revisão são numerados pela contagem de arquivos, não pela `rodada` do grafo, por isso a rodada não serve de chave. O Markdown não grava a seção.
3. **`run.interrupted` não leva etapa nem `stage_run_id`** (os 5 reais são `lease_expired`). Ele fecha todo intervalo aberto da execução no horário do último evento daquele `stage_run_id` antes dele. Um `stage.started` que chega com o intervalo do mesmo `stage_run_id` ainda aberto fecha o anterior pela mesma regra. Custo se errada: minutos a menos numa execução que caiu.
4. **`run.paused` fecha todo intervalo aberto da execução** no horário do evento.
5. **Etapa dos eventos:** `stage.started` leva `stage` no payload; `stage.succeeded`, `stage.failed` e `stage.result` só pelo `JOIN` com `stage_runs` pelo `stage_run_id`.
6. **Tokens somam as tentativas:** de cada chamada, a soma de `tentativas[].tokens` quando existe, senão `tokens`; chamada sem tokens não soma. Pasta `chamadas/` ausente: `tokens_*` e `chamadas` nulos.
7. **Achados graves** são os `findings` de um `stage.result` com `gate.approved` falso; os `findings` de gate aprovado entram em `avisos` junto com `gate.metrics.avisos` e `gate.metrics.embalagem_avisos`. Custo: `demanda_ausente` e afins passam a contar como aviso também no passado.
8. **Execuções analisadas:** `status` em `completed` ou `failed` e `is_read_only = 0`. Cancelada por conflito de pauta não é desfecho de fluxo e fica de fora.
9. **Versão do cálculo:** `dados_json` leva `calculo` (constante `CALCULO = 1`); resumo com outra versão é recalculado, como o de `terminou_em` diferente de `runs.finished_at`.
10. **"Roteiro e plano"** no gráfico de etapas é a mediana, por vídeo, de `roteiro + plano_midia`; Preparação e Validação ficam fora do gráfico e dentro da tabela (oito etapas).
11. **Período da tela:** "Desde o início" (padrão), 7, 30 e 90 dias.
12. **`analise_fluxos` vive no bloco de experimentos** (presente onde `placar_experimentos` está, inclusive pausada e em `pedido_video`), porque precisa das `Settings` que o bloco já tem.
13. **O detalhe do fluxo é parte da página**, aberto por clique na linha da tabela ou no nome, sem rota própria; os dados vêm da mesma resposta.
14. **O público usa o mesmo conjunto de execuções da aba Experimentos** (todas as execuções do canal com `publicacao.json` concluído no canal, inclusive importadas e de qualquer estado), filtrado por formato, período e autor pelos metadados da execução, tenha ou não resumo de produção. A produção usa o conjunto da decisão 8. Sem filtro, o público bate com a aba Experimentos.
15. **Pendências herdadas entram aqui:** o helper `registrar_marco` (Projeto 2) e as quatro pendências da base de gráficos marcadas "antes do Projeto 3" (Projeto 1).

## Review Focus

1. Execução sem pasta, sem eventos ou com arquivo ilegível: resumo com campos nulos, nunca derruba a rota (Tarefa 5).
2. Snapshot antigo sem `fluxo_geracao` conta como `padrao`; snapshot malformado é pulado com log (Tarefa 5).
3. Execução terminada de novo depois de editada: o resumo é recalculado e não duplica (Tarefa 5).
4. Filtro que não deixa nenhuma execução: indicadores e gráficos em estado vazio, sem divisão por zero (Tarefas 6, 7 e 10).
5. Fluxo com 1 ou 2 vídeos: nenhuma mediana desenhada, nenhum vencedor sugerido (Tarefas 6 e 10).

---

### Task 1: Helper `registrar_marco` (pendência do Projeto 2)

**Files:**
- Modify: `src/forge/services/atividades.py`, e cada ponto de escrita que monta um `Marco` fora de `registrar` (grep `registrar(` em `src/forge/`: `services/control_plane.py`, `services/worker.py`, `repositories/board_criativo.py`, `repositories/shorts.py`, `services/shorts.py`, `services/publicacao.py`, `services/mente_canal_plano.py`, `repositories/mente_canal.py`, `repositories/mente_canal_plano.py`, `repositories/fluxos_geracao.py`, `repositories/mente_canal_experimentos.py`, `repositories/mente_canal_estudos.py`, `api/routes/mente_canal_estudos.py`, `api/routes/publication.py`)
- Test: `tests/services/test_atividades.py`

**Interfaces:**
- Produces: `registrar_marco(alvo: sqlite3.Connection | Database, construir: Callable[[], Marco | None]) -> bool`. Chama `construir()` sob `try/except Exception`; exceção vira o log `atividade_nao_registrada` com `erro` e `construtor` (nome qualificado da função) e devolve `False`; `None` devolve `False` sem log; senão delega a `registrar`.

- [ ] **Step 1: Testes que falham** — construtor que levanta `ValueError` dentro de `db.transaction(immediate=True)`: devolve `False`, log capturado com `structlog.testing.capture_logs()`, e a transação segue utilizável (uma escrita seguinte é confirmada); construtor que devolve `None`: `False`, nada gravado; construtor normal: igual a `registrar`.
- [ ] **Step 2:** `uv run pytest tests/services/test_atividades.py -q` falha.
- [ ] **Step 3:** Implementar e trocar cada `registrar(alvo, marco_x(...))` dos pontos de escrita por `registrar_marco(alvo, lambda: marco_x(...))`, sem mudar argumentos, chaves nem o lugar da chamada. O preenchimento do passado (`services/atividades_retroativas.py`) não muda: ele já tolera por linha.
- [ ] **Step 4:** Passa; `uv run pytest -q` mantém o resultado de antes (falha conhecida: `test_get_publication_expoe_short_e_checklist`).
- [ ] **Step 5: Commit** `refactor: marco montado e gravado sob uma so protecao`

---

### Task 2: Base de gráficos — pendências do Projeto 1

**Files:**
- Modify: `web/app/globals.css` (bloco `.grafico`), `web/components/graficos/eixos.tsx`, `grafico-faixa.tsx`, `grafico-colunas.tsx`, `grafico-linha.tsx`, `web/lib/graficos.ts`
- Test: `web/lib/graficos.test.ts`, `web/components/graficos/grafico-faixa.test.tsx`, `web/components/graficos/eixos.test.tsx` (crie se não existir)

**Interfaces:**
- Produces: `larguraDeTexto(texto: string, papel: "nome" | "nota" | "valor" | "referencia" = "valor"): number` em `eixos.tsx`, única estimativa de largura (px por caractere: nome 7, nota 6,5, valor 6,5, referência 6); prop opcional `unidadeEixo?: string` em `GraficoFaixa`, passada como `sufixo` a `GradeDeValor` (sem ela, nada muda).

- [ ] **Step 1: Testes que falham**
  - `escalaLinear([-10, 10], [0, 100])(-5) === 25` (hoje dá 0) e valor não finito continua indo para `d0`.
  - `GraficoFaixa` com `unidadeEixo="rodadas"`: a última marca do eixo termina em " rodadas"; sem a prop, nenhuma marca leva unidade.
  - `larguraDeTexto("abcd", "nome") === 28` e `larguraDeTexto("abcd") === 26`.
- [ ] **Step 2:** `npx vitest run lib/graficos.test.ts components/graficos` falha (de `web/`).
- [ ] **Step 3:** Implementar. Trocar todas as constantes soltas (`eixos.tsx` 60, 100, 101; `grafico-faixa.tsx` 45; `grafico-colunas.tsx` 39; `grafico-linha.tsx` 133 e 176 — confirme as linhas no código) por `larguraDeTexto` com o papel certo; onde o código divide uma largura útil por px por caractere, use a mesma tabela. `escalaLinear` aceita valores negativos dentro do domínio. Em `.grafico`, `contain: inline-size` (a largura medida por `useLargura` deixa de ser alimentada pelo próprio SVG); toda grade de painéis lado a lado usa trilhas `minmax(0, 1fr)`, nunca `auto` — anote isso no comentário da regra. Antes, leia o CSS dos contêineres dos gráficos que já existem (o da Linha do tempo e o `SerieDiaria` de Vídeos e insights) e diga no relatório por que nenhum deles se ajusta ao conteúdo (com `contain: inline-size`, um pai que se ajusta ao conteúdo daria largura zero). O aceite visual do fim confere.
- [ ] **Step 4:** Passa; `npx vitest run` inteiro passa; `npx tsc --noEmit` e `npm run lint` sem problema novo.
- [ ] **Step 5: Commit** `fix(web): pendencias da base de graficos antes do P3`

---

### Task 3: Domínio — dimensões do revisor e tempo por etapa

**Files:**
- Create: `src/forge/domain/analise_fluxos.py`
- Test: `tests/domain/test_analise_fluxos.py`

**Interfaces:**
- Produces:

```python
DIMENSOES: tuple[str, ...] = ("fact_check", "story", "retention", "canal", "pauta", "fluxo", "outras")
def normalizar_dimensao(rotulo: str) -> tuple[str, ...]     # sem repetição, na ordem de DIMENSOES

@dataclass(frozen=True)
class EventoEtapa:
    kind: str                     # stage.started | stage.succeeded | stage.failed | run.paused | run.interrupted | outro
    stage_run_id: str | None
    etapa: str | None
    em: datetime                  # com fuso

def tempo_por_etapa(eventos: Sequence[EventoEtapa]) -> tuple[dict[str, float], dict[str, int]]
    # (minutos por etapa, reinícios por etapa); eventos na ordem do id
```

Regra de `normalizar_dimensao` (spec): minúsculas; corta o que vem depois de "—"; separa por "/" e por " e "; apara; mapeia `"fluxo de geração"` → `fluxo` e `"aderência à pauta"` → `pauta`; cada parte em `DIMENSOES` (menos `outras`) conta uma vez; nenhuma reconhecida → `("outras",)`.

Regra de `tempo_por_etapa` (spec e decisões 3 a 5): intervalo por `stage_run_id`, aberto em `stage.started` (etapa do evento); fecha em `stage.succeeded`/`stage.failed` do mesmo `stage_run_id` no horário do evento; `run.paused` fecha todos os abertos no horário do evento; `run.interrupted` fecha cada aberto no horário do último evento (qualquer `kind`) daquele `stage_run_id` antes dele; `stage.started` com o mesmo `stage_run_id` ainda aberto fecha o anterior pela regra do `interrupted`. Intervalo que nunca fecha é descartado. Minutos somam por etapa; reinícios por etapa = `stage.started` daquela etapa menos 1 (mínimo 0).

- [ ] **Step 1: Testes que falham**

```python
ROTULOS_REAIS = {
    "fact_check": ("fact_check",), "story": ("story",), "retention": ("retention",),
    "story / retention": ("story", "retention"), "canal": ("canal",), "pauta": ("pauta",),
    "story — coerência da tese": ("story",), "retention e canal — duração e progressão": ("retention", "canal"),
    "fluxo de geração": ("fluxo",), "Fluxo de geração": ("fluxo",), "fact_check / retention": ("fact_check", "retention"),
    "canal — aderência à pauta": ("canal",), "canal / duração": ("canal",), "canal / aderência à pauta": ("canal", "pauta"),
}
def test_os_14_rotulos_reais(): ...                         # cada um dá a tupla acima
def test_rotulo_desconhecido_vira_outras(): ...             # "ritmo" -> ("outras",); "" -> ("outras",)
def test_pausa_e_retomada_somam_os_dois_intervalos(): ...   # started 10:00, paused 10:20, started 11:00 (mesmo stage_run), succeeded 11:15 -> 35 min, reinicios 1
def test_interrompida_fecha_no_ultimo_evento_da_etapa(): ...# started 10:00, evento da etapa 10:30, interrupted 15:00 -> 30 min (não 300)
def test_intervalo_sem_fecho_e_descartado(): ...
def test_etapas_em_paralelo_somam_cada_uma(): ...           # audio e imagens 10:00-10:40 -> 40 e 40
def test_nova_tentativa_conta_reinicio(): ...               # dois stage_run da mesma etapa, cada um fechado
```

- [ ] **Step 2:** `uv run pytest tests/domain/test_analise_fluxos.py -q` falha.
- [ ] **Step 3:** Implementar (sem I/O).
- [ ] **Step 4:** Passa.
- [ ] **Step 5: Commit** `feat: dimensoes do revisor e tempo por etapa`

---

### Task 4: Avisos dos gates passam a ser guardados

**Files:**
- Modify: `src/forge/executors/roteiro.py` (~291-325, `ScriptExecutor.validate`), `src/forge/agents/embalagem.py` (~324-375, `embalar`), `src/forge/executors/plano_midia.py` (`_planejar` ~415, `execute`, `validate` ~441-552)
- Test: `tests/executors/test_roteiro.py` e `tests/executors/test_plano_midia.py` (ou os arquivos de teste existentes desses executores — descubra-os), `tests/agents/test_embalagem.py`

**Interfaces:**
- Produces: `gate.metrics["avisos"]: dict[str, int]` no roteiro (aprovado e reprovado; `{}` sem aviso); `embalar_com_relatorio(...) -> tuple[Embalagem, int, dict[str, int]]` (embalagem, tentativa que passou, avisos por código), com os mesmos parâmetros de `embalar`; `embalar` continua com a assinatura e o retorno de hoje, chamando a nova. `gate.metrics["embalagem_tentativas"]: int` e `gate.metrics["embalagem_avisos"]: dict[str, int]` no plano de mídia aprovado quando a embalagem rodou nesta execução; no caminho de reaproveitamento (`reusar_plano_abertura`) as duas chaves ficam ausentes. `gate.findings` não muda em nenhum dos dois.

Antes de escrever: confira o tipo declarado de `GateResult.metrics` (`domain/execucao.py`) e todo leitor de métricas de etapa — a validação do resultado do processo filho pelo pai (`services/subprocesso.py`; a produção já teve falhas `invalid_event`), `EventosRepository.latest_stage_metrics`, o contrato do painel (`web/lib/contracts.ts`) e quem desenha métricas de etapa no painel — e diga no relatório que cada um aceita um valor aninhado (`dict`). Se algum não aceitar, pare e relate.

- [ ] **Step 1: Testes que falham** — um teste faz o caminho inteiro: `StageChildResult` com as métricas novas, serializado como o processo filho emite e lido como o pai lê, sem `invalid_event`. Roteiro aprovado com dois avisos `aberturas_parecidas_aviso` e um de outro código: `metrics["avisos"] == {"aberturas_parecidas_aviso": 2, "<codigo>": 1}` e `findings == []`; reprovado mantém os graves em `findings` e os avisos em `metrics`; embalagem aprovada na segunda tentativa com um aviso: `embalar_com_relatorio` devolve `tentativa == 2` e o aviso; plano de mídia aprovado leva `embalagem_tentativas` e `embalagem_avisos`; reaproveitado não leva.
- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar; o plano de mídia guarda tentativa e avisos em atributos da instância, como já guarda `_estado_demanda`.
- [ ] **Step 4:** Passa; `uv run pytest tests -q -k "roteiro or plano_midia or embalagem"` mantém o resultado de antes.
- [ ] **Step 5: Commit** `feat: avisos do roteiro e da embalagem ficam no gate`

---

### Task 5: Resumo por execução (`producao_runs`, v18)

**Files:**
- Modify: `src/forge/repositories/migrations.py` (v18), `src/forge/domain/analise_fluxos.py`
- Create: `src/forge/repositories/producao_runs.py`, `src/forge/services/analise_fluxos.py`
- Test: `tests/services/test_analise_fluxos_resumo.py`, `tests/repositories/test_schema.py` (versão)

**Interfaces:**
- Consumes: `normalizar_dimensao`, `EventoEtapa`, `tempo_por_etapa` (Tarefa 3); `versao_da_run` e `formato_da_run`; `ator_da_execucao` de `domain/atividade.py`; `listar_chamadas` (tokens) e `ler_chamada` (seção da revisão) de `services/chamadas_modelo.py`; `ler_instante`.
- Produces:

```sql
CREATE TABLE producao_runs (
  run_id TEXT PRIMARY KEY, canal_id TEXT NOT NULL, fluxo_id TEXT NOT NULL, versao TEXT,
  formato TEXT NOT NULL CHECK(formato IN ('longo','short')), autor TEXT NOT NULL CHECK(autor IN ('criador','mente')),
  criado_em TEXT NOT NULL, terminou_em TEXT NOT NULL, dados_json TEXT NOT NULL, calculado_em TEXT NOT NULL);
CREATE INDEX idx_producao_runs_canal ON producao_runs(canal_id, formato, criado_em);
```

```python
# domain/analise_fluxos.py
CALCULO = 1
ETAPAS = ("preparacao", "pesquisa", "roteiro", "plano_midia", "audio", "imagens", "montagem", "validacao")

@dataclass(frozen=True)
class ResumoExecucao:
    run_id: str; canal_id: str; fluxo_id: str; versao: str | None; formato: str; autor: str
    tema: str | None; criado_em: datetime; terminou_em: datetime; dados: dict[str, Any]

# services/analise_fluxos.py
def resumo_da_execucao(db: Database, run_id: str, runs_dir: Path) -> ResumoExecucao | None
def resumos_do_canal(db: Database, canal_id: str, runs_dir: Path) -> list[ResumoExecucao]

# repositories/producao_runs.py
class ProducaoRunsRepository:
    def __init__(self, db: Database) -> None
    def do_canal(self, canal_id: str) -> dict[str, ResumoExecucao]
    def gravar(self, conn: sqlite3.Connection, resumo: ResumoExecucao, calculado_em: datetime) -> None   # INSERT OR REPLACE
```

`dados` (chaves fixas, todas presentes; ausência de dado é `None`): `calculo`, `status`, `falha_codigo`, `falha_etapa`, `rodadas_revisao`, `reescritas`, `notas` (`[{"dimensoes": [...], "secao": str | None}]`, uma por nota), `palavras`, `achados` (`{etapa: {codigo: n}}`), `avisos` (`{codigo: n}`), `reinicios` (`{etapa: n}`), `minutos_por_etapa` (`{etapa: minutos}`, só etapas com intervalo), `minutos_maquina`, `minutos_parede`, `tokens_entrada`, `tokens_saida`, `chamadas`.

Origens (spec, decisões 2, 5 a 8):
- pasta = `runs_dir / run_id`; `rodadas_revisao` = quantos `04-review-r*.md`; `reescritas` = quantos `03-write-r*.md`; notas = linhas `^- \[([^\]]+)\]` de cada `04-review-rN.md`.
- eventos da execução por `id`, com `LEFT JOIN stage_runs` para a etapa; `stage.result` com `payload.gate`: `palavras` = `metrics.palavras_total` do último `stage.result` da etapa `roteiro`; achados e avisos pela decisão 7.
- `falha_codigo` = `runs.failure_code`; `falha_etapa` = `stage` da tentativa mais recente com `failure_code` (só para `failed`).
- `minutos_maquina` = soma de `minutos_por_etapa` (nulo sem intervalo); `minutos_parede` = `finished_at - created_at`.
- `resumos_do_canal`: lê `runs` analisáveis do canal (decisão 8) e as linhas guardadas numa conexão curta; recalcula as que faltam, as de `terminou_em` diferente de `runs.finished_at` e as de `calculo` diferente; grava as novas numa transação `immediate` só de escrita; devolve todas. Se a escrita falhar (`sqlite3.Error`, por exemplo o worker segurando a trava), devolve assim mesmo os resumos calculados e loga `analise_fluxos_resumo_nao_gravado`; a próxima leitura tenta gravar de novo. Execução que não pode ser resumida (snapshot malformado, data ilegível) fica de fora com o log `analise_fluxos_run_ignorada` (`run_id`, `erro`), sem derrubar as outras. Arquivo ou pasta ausente não é erro: o campo fica `None`.

- [ ] **Step 1: Testes que falham** — monte uma pasta de exemplo em `tmp_path` (dois `03-write`, dois `04-review` com as linhas de nota de verdade, `chamadas/005-roteiro-review.json` com `estruturado.notas[].secao` e `tentativas`) e eventos de uma execução pausada e retomada:

```python
def test_resumo_de_uma_pasta_de_exemplo(db, tmp_path): ...       # rodadas 2, reescritas 2, notas com dimensões normalizadas e seção, tokens somando tentativas
def test_tempo_da_execucao_pausada_e_retomada(db, tmp_path): ... # soma os dois intervalos
def test_falha_traz_codigo_e_etapa(db, tmp_path): ...
def test_sem_pasta_e_sem_chamadas_da_nulos(db, tmp_path): ...    # rodadas 0, tokens None, sem erro
def test_snapshot_sem_fluxo_e_padrao(db, tmp_path): ...
def test_snapshot_malformado_e_pulado_com_log(db, tmp_path): ...
def test_recalcula_quando_termina_de_novo(db, tmp_path): ...     # muda finished_at: uma linha só, dados novos
def test_recalcula_quando_o_calculo_muda(db, tmp_path, monkeypatch): ...
def test_cancelada_e_importada_ficam_fora(db, tmp_path): ...
def test_secao_nula_quando_as_listas_nao_casam(db, tmp_path): ...   # tamanho diferente, e mesmo tamanho com rótulo trocado
def test_escrita_que_falha_devolve_os_resumos(db, tmp_path, monkeypatch): ...   # gravar levanta sqlite3.OperationalError: lista completa, log, nada gravado
```

- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar (migração com `CREATE TABLE` simples no padrão de `_upgrade_v16_to_v17`; troque os literais `17` dos testes de versão por `LATEST_SCHEMA_VERSION`, e os testes de rebaixamento que recriam o esquema derrubam `producao_runs` como já derrubam `atividades`).
- [ ] **Step 4:** Passa; `uv run pytest -q` sem falha nova.
- [ ] **Step 5: Commit** `feat: resumo de producao por execucao (v18)`

**Conferência de quem conduz o plano, antes da Tarefa 6:** rodar `resumos_do_canal` sobre uma cópia do banco de produção (credencial apagada) com os arquivos de revisão e de chamadas copiados, e conferir os fatos medidos da spec: o `minutos_maquina` de toda execução fica igual ou acima da soma de `stage_runs` dela; a execução que a spec cita fica perto de 118 min, não de 1.189; a mediana do Padrão fica perto de 118 min. Divergência volta para a Tarefa 3 ou 5 antes de seguir.

---

### Task 6: Agregação pura e base de público

**Files:**
- Modify: `src/forge/domain/analise_fluxos.py`, `src/forge/services/mente_canal_experimentos.py`
- Test: `tests/domain/test_analise_fluxos.py`, `tests/services/test_mente_canal_experimentos.py`

**Interfaces:**
- Produces:

```python
GRUPOS_ETAPA: dict[str, tuple[str, ...]] = {"pesquisa": ("pesquisa",), "roteiro": ("roteiro", "plano_midia"),
                                            "audio": ("audio",), "imagens": ("imagens",), "montagem": ("montagem",)}
def mediana_com_n(valores: Iterable[float | None]) -> dict    # {"mediana": float | None, "n": int}; ignora None
def agregar(resumos: Sequence[ResumoExecucao]) -> list[dict]  # um por (fluxo_id, versao, formato), na ordem de maior "gerados"

# services/mente_canal_experimentos.py
@dataclass(frozen=True)
class RunPublicada:
    run_id: str; fluxo_id: str; versao: str | None; formato: str; autor: str; criado_em: datetime; video_id: str

@dataclass(frozen=True)
class BasePublico:
    canal: list[VideoJanelas]              # todos os vídeos do canal com formato e janelas (como placar() monta hoje)
    runs: list[RunPublicada]               # exatamente as execuções que placar() conta como amostra (decisão 14)
ExperimentosMente.base_publico(self) -> BasePublico   # placar() passa a usá-la; comportamento de placar() não muda
```

Cada grupo de `agregar`: `fluxo_id`, `versao`, `formato`, `gerados`, `concluidos`, `falhas` (`{codigo: n}`), `rodadas` (mediana com `n` dos concluídos), `minutos_maquina` e `minutos_parede` (idem), `tokens` (mediana de entrada+saída dos concluídos com tokens), `etapas` (`{grupo de GRUPOS_ETAPA: mediana com n}`, por vídeo concluído, somando as etapas do grupo; vídeo sem nenhuma etapa do grupo não entra naquele `n`), `etapas_tabela` (`{etapa de ETAPAS: mediana com n}`), `notas` (`{dimensao: {"total": n, "por_video": float}}`, `por_video` = total dividido pelos vídeos do grupo com `rodadas_revisao > 0`), `pontos` (`[{run_id, status, tema, criado_em, rodadas, minutos_maquina, tokens, falha_codigo, falha_etapa}]`, do mais antigo ao mais novo).

- [ ] **Step 1: Testes que falham** — `agregar` com amostra abaixo de 3 (dois concluídos: mediana presente com `n == 2`, o desenho é decisão do painel); falha fora das medianas e dentro de `falhas`; "roteiro" soma roteiro e plano de mídia; notas por dimensão com `por_video`; entrada vazia devolve `[]`; `placar()` devolve exatamente o mesmo que antes num cenário de teste existente (rode os testes de `test_mente_canal_experimentos.py` antes e depois).
- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Passa.
- [ ] **Step 5: Commit** `feat: agregacao por fluxo e base de publico`

---

### Task 7: Rota `GET /api/canais/{canal}/fluxos/analise`

**Files:**
- Create: `src/forge/api/routes/fluxos.py`
- Modify: `src/forge/services/analise_fluxos.py`, `src/forge/api/app.py`
- Test: `tests/api/test_fluxos.py`

**Interfaces:**
- Consumes: `resumos_do_canal` (Tarefa 5), `agregar`, `BasePublico` (Tarefa 6), `calcular_placar`, `ExperimentosMente.versoes()`, `faixa_de_dias_locais` de `services/atividades.py`, `exigir_canal`.
- Produces: `analise_do_canal(db, settings, canal, *, formato, de=None, ate=None, autor=None) -> dict` em `services/analise_fluxos.py`, e a rota com parâmetros `formato: Literal["longo","short"] = "longo"`, `de`, `ate` (datas locais inclusivas; um sem o outro é aceito), `autor: Literal["criador","mente"] | None`. Resposta:

```json
{"formato": "longo", "fuso": "America/Sao_Paulo", "lido_em": "...",
 "resumo": {"gerados": 14, "concluidos": 10, "falhas": 4, "fluxos_em_uso": 3,
            "rodadas": {"mediana": 3, "n": 10}, "minutos_maquina": {"mediana": 110.2, "n": 10}},
 "canal": {"mediana_d7": 16, "n_d7": 16},
 "fluxos": [{"fluxo_id": "padrao", "versao": "e3b0c44298fc", "nome": "Padrão", "descricao": "...", "instrucoes": null,
             "estado": "experimental", "origem": "embutido", "atual": true, "versoes_do_fluxo": 1,
             "producao": {"...": "grupo de agregar, sem pontos"}, "pontos": [],
             "publico": {"d7": {"amostra": 4, "mediana": 18, "mediana_canal": 16, "razao": 1.1}, "d28": {},
                         "confianca_maxima": "baixa",
                         "pontos": [{"run_id": "...", "video_id": "...", "views_d7": 21, "publicado_em": "..."}]}}]}
```

Regras: o período filtra pela data de criação no fuso `mente_canal_fuso`; `fluxos` traz um item por (fluxo, versão) do formato pedido com pelo menos uma execução no filtro; `nome`, `descricao`, `instrucoes`, `estado`, `origem` e `atual` vêm de `ExperimentosMente.versoes()` (versão sem linha: nome do snapshot, `experimental`); `versoes_do_fluxo` conta as versões daquele `fluxo_id` que aparecem na resposta; o bloco `publico` é `calcular_placar(base.canal, por_versao)` com `por_versao` montado de `base.runs` filtradas por formato, período e autor (decisão 14, independente de haver resumo de produção), e os pontos com `views_d7` não nulo; um fluxo que só tem público no filtro (por exemplo, execução importada) também entra em `fluxos`, com `producao` zerado; `canal.mediana_d7` usa todos os vídeos do formato. Nada de YouTube.

- [ ] **Step 1: Testes que falham** (`client`, `services`, `autenticar`; execuções e pastas criadas nos testes)

```python
def test_analise_com_tres_fluxos(client, services, tmp_path): ...          # padrao, comentarios e gancho-inicial, contagens e pontos
def test_filtro_de_formato_nunca_mistura(client, services, tmp_path): ...
def test_periodo_usa_o_dia_local(client, services, tmp_path): ...
def test_autor_filtra_producao_e_publico(client, services, tmp_path): ...
def test_sem_filtros_o_publico_bate_com_experimentos(client, services, tmp_path): ...   # d7 igual ao GET experimentos, com uma execução importada publicada no cenário
def test_filtro_vazio_devolve_zeros_e_lista_vazia(client, services): ...
def test_canal_sem_acesso_e_404(client): ...
def test_nao_chama_o_youtube(client, services, tmp_path, monkeypatch): ...  # leitores/clientes do YouTube substituídos por falsos que falham se chamados
```

- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar; registrar o roteador em `create_app` com `prefix="/api"`.
- [ ] **Step 4:** Passa.
- [ ] **Step 5: Commit** `feat: rota da analise por fluxo`

---

### Task 8: Ferramenta `analise_fluxos` da Mente

**Files:**
- Modify: `src/forge/services/mente_canal_ferramentas.py`, `src/forge/services/analise_fluxos.py`, `src/forge/prompts/mente_canal_ciclo_semanal.md`
- Test: `tests/services/test_mente_canal_ferramentas.py`, `tests/services/test_mente_canal.py`

**Interfaces:**
- Produces: `analise_compacta(analise: dict) -> dict` em `services/analise_fluxos.py`; ferramenta `analise_fluxos`, entrada `EntradaAnaliseFluxos(formato: Literal["longo","short"] = "longo")`, declarada em `_ferramentas_de_experimento` ao lado de `placar_experimentos` (presente também com a Mente pausada), em `PEDIDO_VIDEO`, fora de `ESCRITA`. Saída: `{"formato", "versoes": [{fluxo_id, versao, nome, estado, gerados, concluidos, falhas, rodadas, minutos_maquina, tokens, notas_top (as 5 dimensões de maior total, com total e por_video), confianca_maxima, d7: {amostra, mediana, mediana_canal, razao}}]}`; sem instruções, sem pontos, sem listas de execuções. Descrição: o que devolve, "Não gasta cota." e `AVISO_DADOS`.

- [ ] **Step 1: Testes que falham** — conjuntos exatos atualizados (`EXPERIMENTO` e o conjunto da sessão pausada com `analise_fluxos`, `PEDIDO_VIDEO_FERRAMENTAS`); `analise_fluxos not in ESCRITA`; a saída cabe em `LIMITE_SAIDA` com 10 versões e não tem as chaves `instrucoes` nem `pontos`; o prompt semanal manda ler `analise_fluxos` antes de `criar_fluxo` e mantém as frases que os testes já conferem ("no máximo um fluxo por semana", "rebaixou", "propor_promocao").
- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar; no item 8 do prompt semanal, antes de `criar_fluxo`: ler `analise_fluxos` para ver onde cada fluxo falha e o que o revisor mais cobra.
- [ ] **Step 4:** `uv run pytest tests/services/test_mente_canal_ferramentas.py tests/services/test_mente_canal.py -q` passa.
- [ ] **Step 5: Commit** `feat: ferramenta analise_fluxos da mente`

---

### Task 9: Painel — dados e funções puras

**Files:**
- Create: `web/lib/fluxos.ts`, `web/lib/fluxos.test.ts`

**Interfaces:**
- Consumes: `studioRequest` de `web/lib/api.ts`; tipos de gráfico de `web/components/graficos` (`LinhaFaixa`, `LinhaEmpilhada`, `ItemOrdenado`); `urlRun` de `web/lib/mente-experimentos.ts`.
- Produces: tipos espelhando a resposta da Tarefa 7 (`AnaliseFluxos`, `FluxoAnalise`, `PontoProducao`, `PontoPublico`, `MedianaN`); `FiltroFluxos { formato: "longo" | "short"; periodo: "tudo" | "7" | "30" | "90"; autor: "todos" | "criador" | "mente" }`; `FontesFluxos { analise(canal: string, filtro: FiltroFluxos, agora: Date, fuso: string): Promise<AnaliseFluxos> }` e `fontesFluxos`; funções puras:

```ts
export function nomeDoFluxo(f: FluxoAnalise): string                 // nome, e " · " + versão curta (8) quando versoes_do_fluxo > 1
export function linhasRodadas(fluxos: FluxoAnalise[]): LinhaFaixa[]   // um ponto por execução; falha com valor e `falhou` = rotuloFalha; nota "N vídeos · mediana M" (mediana só com n >= 3)
export function linhasEtapas(fluxos: FluxoAnalise[]): LinhaEmpilhada[] // valores por GRUPOS_ETAPA (pesquisa, roteiro, audio, imagens, montagem); nota "N vídeos"
export function itensNotas(f: FluxoAnalise): ItemOrdenado[]           // por dimensão, valor = total, detalhe "x,y por vídeo"
export function linhasPublico(fluxos: FluxoAnalise[]): LinhaFaixa[]   // views D+7; nota "N vídeos com 7 dias fechados · mediana M" ou "nenhum vídeo com 7 dias fechados"
export function rotuloFalha(codigo: string | null): string            // audio_incomplete "áudio incompleto"; research_gate_failed "pesquisa sem fontes suficientes"; script_gate_failed "roteiro reprovado no gate"; senão o código
export function amostraPequena(fluxos: FluxoAnalise[]): boolean       // nenhum fluxo acima de confiança "baixa"
export const ROTULO_DIMENSAO: Record<string, string>                  // fact_check "Checagem de fatos", story "História", retention "Retenção", canal "Voz do canal", pauta "Pauta", fluxo "Fluxo de geração", outras "Outras"
export const ROTULO_GRUPO_ETAPA: Record<string, string>               // pesquisa "Pesquisa", roteiro "Roteiro e plano", audio "Áudio", imagens "Imagens", montagem "Montagem"
export const COR_GRUPO_ETAPA: Record<string, string>                  // var(--e-pesquisa), var(--e-roteiro), var(--e-audio), var(--e-imagens), var(--e-montagem)
```

`fontesFluxos.analise` converte `periodo` em `de`/`ate` (dias locais no fuso, mesma conta de `web/lib/atividades.ts`) e omite os dois em "tudo"; `autor` "todos" omite o parâmetro.

- [ ] **Step 1: Testes que falham** — cada função com uma resposta de exemplo de três fluxos (um com 2 vídeos: nota sem mediana); `rotuloFalha` nos três códigos e num desconhecido; `fontesFluxos.analise` monta a URL certa para "tudo" e "30" (`vi.stubGlobal("fetch")`).
- [ ] **Step 2:** `npx vitest run lib/fluxos.test.ts` falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Passa; `npx tsc --noEmit` sem erro novo.
- [ ] **Step 5: Commit** `feat(web): dados da analise por fluxo`

---

### Task 10: Painel — a tela Fluxos

**Files:**
- Create: `web/components/fluxos.tsx`, `web/components/fluxos.test.tsx`, `web/app/canais/[canal]/fluxos/page.tsx`
- Modify: `web/components/sidebar.tsx`, `web/components/sessao-studio.tsx`, `web/app/globals.css`

**Interfaces:**
- Consumes: Tarefa 9; `PainelGrafico`, `Indicadores`, `Indicador`, `GraficoFaixa` (com `unidadeEixo`), `GraficoBarrasEmpilhadas` (sem `comTotal`), `GraficoBarrasOrdenadas`, `TabelaDados`, `FiltrosPainel`; `ROTULO_ESTADO` e `rotuloConfianca`; `duracao` de `web/lib/graficos.ts`.
- Produces: `export function Fluxos({ canal, fontes = fontesFluxos, agora = () => new Date() }: { canal: string; fontes?: FontesFluxos; agora?: () => Date })`, e o estado `selecionado: string | null` (chave `fluxo_id:versao`) que a Tarefa 11 usa para o detalhe.

Tela, de cima para baixo, conforme a tela-modelo (hierarquia, espaçamento e textos dela, com os tokens do painel; onde a spec diz outra coisa, a spec):

1. Cabeçalho: "Fluxos de geração"; subtítulo "Como cada fluxo se comporta na produção e com o público. Cada ponto é um vídeo, nunca uma média escondida."; à direita "Lido às HH:MM" de `lido_em`.
2. `FiltrosPainel`: Formato (segmentado: Longo, Short), Período (seleção: Desde o início, Últimos 7 dias, Últimos 30 dias, Últimos 90 dias), Autor (segmentado: Todos, Você, Mente).
3. Indicadores: "Vídeos longos gerados"/"Shorts gerados" (detalhe "N fluxos em uso"); "Concluídos" ("C de G", detalhe "F falharam antes do vídeo"); "Rodadas de revisão" (mediana, detalhe "mediana de N roteiros aprovados"); "Tempo de máquina" (`duracao`, detalhe "mediana de N vídeos concluídos").
4. Grade de dois painéis (`minmax(0, 1fr)`, uma coluna abaixo de 900 px): "Rodadas de revisão até o roteiro passar" (`GraficoFaixa`, `unidadeEixo` "rodadas", legenda Concluído/Falhou/Mediana, fonte "arquivos de revisão de cada vídeo (04-review-rN) e estado da execução") e "Tempo de máquina por etapa" (subtítulo "mediana de cada etapa, em minutos; os trechos não somam o total", cinco séries, fonte "eventos de início e fim de cada etapa, todas as retomadas somadas").
5. "Notas do revisor por dimensão" (`GraficoBarrasOrdenadas`), com um `<select>` "Fluxo" no topo do corpo do painel (padrão: o fluxo com mais vídeos); fonte "arquivos de revisão de cada vídeo"; nota com o número de vídeos do fluxo escolhido.
6. Painel largo "Público: views nos 7 primeiros dias" (`GraficoFaixa`, `referencia` = mediana do canal no formato, "Mediana dos longos do canal"/"Mediana dos Shorts do canal"; fonte "YouTube Analytics, janela D+7 fechada há 3 dias ou mais"; `nota` "Amostra pequena: nenhum fluxo passa de confiança baixa ainda" quando `amostraPequena`).
7. "Resumo por fluxo" (`TabelaDados`): Fluxo, Estado, Gerados, Concluídos, Falhas, Rodadas, Tempo, Tokens, Views D+7, Confiança; medianas com "n=…" na célula; `aoClicarLinha` seleciona o fluxo; rodapé "Tokens só existem para vídeos gerados desde 28/11, quando o registro de chamadas entrou."
8. Estados: carregando na primeira leitura; erro com a mensagem e "Tentar de novo"; filtro sem execução: cada painel com `vazio` ("Nenhum vídeo no filtro.") e indicadores em "0".

Comportamento: lê ao montar e a cada mudança de filtro; resposta de um filtro antigo nunca aparece (geração de leitura e chave por filtro, como `web/components/linha-do-tempo.tsx`). Sem sondagem periódica. Toda marca com tabela gêmea.

Barra lateral: entrada "Fluxos" no grupo Acompanhar, logo depois de "Vídeos e insights", `data-screen="fluxos"`, ícone existente diferente do de "Vídeos e insights"; flag `fluxosAtivo` em `Sidebar`, passada por `sessao-studio.tsx` (`pathname === base + "/fluxos"`) e incluída na negação de `insightsAtivo`.

CSS em `globals.css`, seção `/* Fluxos */`, classes `.fluxos-*`; texto só em tokens de texto.

- [ ] **Step 1: Testes que falham** (`fontes` falsas com `vi.fn`)

```tsx
it("mostra indicadores, os quatro painéis e a tabela com os três fluxos", ...)
it("fluxo com dois vídeos não desenha mediana", ...)
it("falha aparece com a forma própria e o motivo na dica", ...)
it("tempo por etapa não imprime total na ponta", ...)
it("trocar formato, período ou autor refaz a leitura com os parâmetros certos", ...)
it("resposta atrasada de um filtro antigo é ignorada", ...)
it("filtro sem execução mostra os estados vazios", ...)
it("aviso de amostra pequena aparece só quando nenhum fluxo passa de baixa", ...)
it("seletor de fluxo troca o gráfico de notas", ...)
it("a barra lateral marca Fluxos e não Vídeos e insights", ...)
```

- [ ] **Step 2:** `npx vitest run components/fluxos.test.tsx` falha.
- [ ] **Step 3:** Implementar componente, página (no molde de `web/app/canais/[canal]/linha-do-tempo/page.tsx`), barra lateral e CSS.
- [ ] **Step 4:** Passa; `npx vitest run` inteiro; `npm run lint` e `npx tsc --noEmit` sem problema novo.
- [ ] **Step 5: Commit** `feat(web): tela fluxos de geracao`

---

### Task 11: Detalhe do fluxo e ligação com a aba Experimentos

**Files:**
- Modify: `web/components/fluxos.tsx`, `web/components/fluxos.test.tsx`, `web/components/mente-experimentos.tsx`, `web/components/mente-experimentos.test.tsx`, `web/app/globals.css`

**Interfaces:**
- Consumes: Tarefas 9 e 10; `urlRun`; `ROTULO_ESTADO`, `ROTULO_ORIGEM`.

Detalhe, aberto abaixo da tabela pelo clique na linha ou no nome (fecha com "Fechar" e com Esc; foco vai para o título do detalhe ao abrir): nome e estado com o link "Decidir na aba Experimentos" (`/canais/{canal}/mente?aba=experimentos`); descrição e instruções (instruções num bloco recolhível, "Sem instruções próprias" quando nulas); versões do mesmo `fluxo_id` presentes na resposta, com estado e origem; tabela das execuções (Data, Tema, Estado, Falha, Rodadas, Tempo, Tokens, link "Abrir" por `urlRun`); falhas por código com `rotuloFalha`; notas do revisor por dimensão em tabela (total e por vídeo).

Na aba Experimentos, em `div.mente-exp-topo`, o link "Ver análise completa" para `/canais/{canal}/fluxos`.

- [ ] **Step 1: Testes que falham** — clique na linha abre o detalhe com as execuções e os links certos; Esc fecha e devolve o foco à linha; fluxo sem instruções mostra o texto; link "Decidir na aba Experimentos"; o link da aba Experimentos aponta para a tela Fluxos.
- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Passa; suíte do painel, lint e tsc sem problema novo.
- [ ] **Step 5: Commit** `feat(web): detalhe do fluxo e ligacao com experimentos`

---

### Task 12: Documentação e portões finais

**Files:**
- Modify: `CLAUDE.md`

- [ ] **Step 1:** Em `CLAUDE.md`, subseção `### Análise por fluxo (produção)` depois de "Linha do tempo do canal", escrita a partir do código como ficou: `producao_runs` (v18) e quando recalcula; de onde sai cada campo do resumo (as decisões 2 a 8 deste plano); a regra do intervalo de etapa; a normalização das dimensões; a agregação e os grupos de etapa; a rota e seus filtros (e que não chama o YouTube); a ferramenta `analise_fluxos` e a mudança no prompt semanal; os avisos que passaram a ser guardados; a tela e o detalhe. Atualize "Gráficos do painel" (`unidadeEixo`, `larguraDeTexto` com papel, `contain: inline-size`, `escalaLinear` com negativos), "Linha do tempo do canal" (`registrar_marco`) e a frase das ferramentas de leitura da Mente.
- [ ] **Step 2:** `uv run pytest -q` — só a falha antiga conhecida.
- [ ] **Step 3:** De `web/`: `npx vitest run`, `npm run lint`, `npx tsc --noEmit` — sem falha, erro ou aviso novo.
- [ ] **Step 4: Commit** `docs: analise por fluxo`

---

### Aceite visual (quem conduz o plano, não um subagente)

Sobre uma **cópia** do banco de produção (backup somente leitura pela API de backup do SQLite), com `UPDATE acesso_canais SET credencial=NULL` na cópia antes de subir a API, `FORGE_MENTE_CANAL_AGENDADOR=false`, sem worker, API e painel desta worktree em outras portas; pasta de execuções da cópia com os arquivos que a análise lê (`04-review-r*.md`, `03-write-r*.md`, `chamadas/*.json`, `video/publicacao.json`), copiados das execuções reais. Conferir contra a tela-modelo: filtros (formato, período, autor), indicadores, os quatro painéis e suas tabelas, foco de teclado num gráfico, o detalhe de um fluxo (abrir, Esc, links), o link da aba Experimentos, e a 390 px de largura sem rolagem lateral. Conferir que os números de público sem filtro batem com a aba Experimentos, e que o gráfico da Linha do tempo continua com a largura certa depois do `contain: inline-size`. A evolução diária de Vídeos e insights não abre sem credencial na cópia: vai como não conferida depois da Tarefa 2. Apagar a cópia ao terminar. O que não der para abrir vai ao criador como não conferido.

---

### Decisões tomadas durante a execução (2026-12-05)

1. **Só chamadas de revisão com `desfecho == "ok"` entram no pareamento da seção** com os arquivos `04-review-rN.md`: uma chamada que falhou não grava arquivo de revisão e deslocaria o pareamento. Custo se errada: nenhum (`secao` ainda não é lida por nenhuma tela nem ferramenta; rever antes de usá-la).
2. **Pasta da execução ausente dá `None`** em rodadas, reescritas e notas (desconhecido); pasta existente sem arquivos dá 0 e lista vazia. Custo: execuções sem pasta saem da mediana de rodadas, e o `n` mostra isso.
3. **Etapa da falha** é a da tentativa cujo `failure_code` é o de `runs.failure_code` (falha antes de invalidada, mais nova primeiro); tokens só somam valores inteiros. Custo: nenhum.
4. **`run.interrupted` fecha cada intervalo aberto no último evento daquele `stage_run_id`** antes dele, e minuto negativo vira zero (horários fora de ordem). Conferido na cópia do banco: a execução que a spec citou deu 118 min de máquina contra 1.190 de parede; nenhuma execução abaixo do total de `stage_runs`; mediana do Padrão longo 118,3 min (n=7).
5. **Ícone próprio `IconFluxos`** na barra lateral, porque o ícone da Fila era o único livre e repetiria. Custo: um ícone a mais.
6. **Gráfico de tempo por etapa não desenha mediana com menos de 3 vídeos** naquela etapa (o trecho fica vazio e a linha diz "amostra pequena"); a tabela gêmea mostra os valores com o `n`.
7. **Trocar um filtro com o detalhe aberto fecha o detalhe** e mantém o foco no filtro (sem salto de rolagem).
8. **A rota de análise tolera `OSError` por execução** (a execução fica de fora com log); um erro de banco geral continua derrubando a rota.

### Pendências

- `secao` das notas: casamento por posição pode errar em execuções antigas com revisões anteriores ao registro de chamadas e sequências de rótulos idênticas. Rever antes de qualquer tela ou ferramenta ler a seção.
- Abridor do detalhe capturado por `document.activeElement` (Safari e Firefox no macOS não focam botão clicado): o retorno do foco pode não acontecer nesses navegadores.
- Execuções que não podem ser resumidas são recalculadas a cada leitura (barato hoje).

### Aceite visual (feito em 2026-12-05)

Sobre cópia do banco de produção com a credencial apagada, API e painel da worktree em outras portas, agendador da Mente desligado: tela Fluxos com os quatro painéis e a tabela; público sem filtro igual ao da aba Experimentos por versão (Padrão 4 vídeos, mediana 18; Gancho inicial 1, 12; Comentários 0); filtros com os parâmetros certos; detalhe por clique, Esc devolve o foco à linha, links certos; foco itinerante num gráfico; link "Ver análise completa" da aba Experimentos; gráfico da Linha do tempo com a largura certa depois do `contain: inline-size`; 390 px sem rolagem lateral; depois da correção final, troca de filtro com detalhe aberto, rótulos de etapa e nota "amostra pequena" conferidos; leitura fria da rota em 0,23 s com 19 execuções. Não conferido: evolução diária de Vídeos e insights depois do `contain` (precisa de credencial) e leitor de tela.
