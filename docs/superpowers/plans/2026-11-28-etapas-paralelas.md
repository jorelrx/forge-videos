# Etapas paralelas (Áudio + Imagens Codex) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Com `image_provider == "codex"`, as etapas Áudio e Imagens da mesma run rodam ao mesmo tempo no Studio, cada uma com progresso próprio, e refazer uma não invalida a outra.

**Architecture:** O domínio ganha um grafo explícito `DEPENDENCIAS`, e `dependentes_de` passa a ser o fecho transitivo dele. Uma função pura decide quais etapas prontas formam um grupo: no máximo uma com recurso local. O `StudioWorker` executa o grupo em threads, cada uma com seu processo filho e todas com um heartbeat compartilhado. Fecha cada etapa quando ela termina e a run só depois do grupo. O control plane e o repositório passam a tratar várias etapas `running`/paradas.

**Tech Stack:** Python 3.13, SQLite (`Database`, conexão por uso), pydantic, pytest, `concurrent.futures`, Next.js/React + vitest no painel.

**Spec:** `docs/superpowers/specs/2026-11-28-etapas-paralelas-design.md`

## Global Constraints

- Mensagens de log, nomes de domínio e eventos em português, `structlog` com key=value (`get_logger(__name__)`), sem f-string em log.
- Ordem canônica `ETAPAS` não muda (painel, `_stage_order_sql`, listas).
- `dependentes_de` continua devolvendo `tuple[StageName, ...]` na ordem de `ETAPAS`.
- Chave nova: `etapas_paralelas: bool = True` em `Settings` (env `FORGE_ETAPAS_PARALELAS`).
- Paralelo só quando no máximo uma etapa do grupo tem recurso local; hoje só Áudio + Imagens com `image_provider == "codex"`.
- Falha de uma etapa não cancela a irmã; a run fica com a falha da primeira na ordem `ETAPAS`.
- Só `_finalizar_run` muda status da run, solta lease e marca o comando de pausa `applied`.
- `StudioWorker` sem seletor injetado se comporta exatamente como hoje (uma etapa por vez): os 16 testes existentes de `tests/services/test_worker.py` passam sem mudança, salvo os ajustes que a Task 2 pede por causa do grafo.
- Testes não usam rede nem processo real de etapa (executores falsos).

## Review Focus

- Cota do Codex esgota nas Imagens enquanto o Áudio roda: Áudio termina `succeeded`, run `failed` com `codex_usage_limit`, retomada roda só Imagens. Teste em Task 4 (`test_falha_de_uma_nao_cancela_a_irma`).
- Worker morre com as duas `running`: o próximo worker interrompe as duas e a retomada reseta as duas. Testes em Task 2 (`test_interrupt_orphan_interrompe_todas_as_running`, `test_resume_reseta_todas_as_paradas`).
- Pausa pedida com as duas rodando: run só vira `paused` depois das duas fecharem, e o lease não cai antes. Teste em Task 4 (`test_pausa_durante_grupo_so_pausa_run_no_fim`).
- Retry do Áudio numa run `completed`: artefatos `image.png` seguem `is_current`. Teste em Task 2 (`test_retry_audio_mantem_imagens`).
- `image_provider == "comfyui"`: grupo é só `[AUDIO]`, depois `[IMAGENS]`, ordem atual. Teste em Task 3 (`test_grupo_comfy_e_sequencial`).

---

### Task 1: Grafo de dependências no domínio

**Files:**
- Modify: `src/forge/domain/operacao.py:75-90` (`ETAPAS`, `dependentes_de`)
- Test: `tests/domain/test_operacao.py`

**Interfaces:**
- Produces: `DEPENDENCIAS: Mapping[StageName, frozenset[StageName]]` (MappingProxyType), `dependentes_de(stage: StageName) -> tuple[StageName, ...]` (mesma assinatura, agora pelo grafo).

- [ ] **Step 1: Write the failing tests**

```python
def test_dependencias_cobre_toda_etapa_e_e_topologica():
    assert set(DEPENDENCIAS) == set(StageName)
    for etapa, deps in DEPENDENCIAS.items():
        for dep in deps:
            assert ETAPAS.index(dep) < ETAPAS.index(etapa)

def test_dependencias_audio_e_imagens_so_do_plano():
    assert DEPENDENCIAS[StageName.AUDIO] == {StageName.PLANO_MIDIA}
    assert DEPENDENCIAS[StageName.IMAGENS] == {StageName.PLANO_MIDIA}
    assert DEPENDENCIAS[StageName.MONTAGEM] == {StageName.AUDIO, StageName.IMAGENS}

def test_dependentes_de_pelo_grafo():
    A, I, M, V, P = (StageName.AUDIO, StageName.IMAGENS, StageName.MONTAGEM,
                     StageName.VALIDACAO, StageName.PLANO_MIDIA)
    assert dependentes_de(A) == (A, M, V)
    assert dependentes_de(I) == (I, M, V)
    assert dependentes_de(P) == (P, A, I, M, V)
    assert dependentes_de(StageName.PREPARACAO) == ETAPAS
    assert dependentes_de(V) == (V,)
```

- [ ] **Step 2: Run** `uv run pytest tests/domain/test_operacao.py -k "dependencias or dependentes" -v` — Expected: FAIL (`DEPENDENCIAS` não existe; `dependentes_de(AUDIO)` inclui IMAGENS).

- [ ] **Step 3: Implement** `DEPENDENCIAS` com os valores da spec §1 (PREPARACAO vazio, PESQUISA←PREPARACAO, ROTEIRO←PESQUISA, PLANO_MIDIA←ROTEIRO, AUDIO←PLANO_MIDIA, IMAGENS←PLANO_MIDIA, MONTAGEM←{AUDIO, IMAGENS}, VALIDACAO←MONTAGEM) e `dependentes_de` como fecho transitivo reverso + o próprio, filtrado na ordem de `ETAPAS`. Exportar `DEPENDENCIAS` onde o módulo exporta.

- [ ] **Step 4: Run** `uv run pytest tests/domain -v` — Expected: PASS. Depois `uv run pytest tests/services/test_control_plane.py tests/repositories -q` e anotar falhas que assumiam a ordem antiga. A Task 2 as resolve, e nenhuma deve ser apagada sem entender.

- [ ] **Step 5: Commit**

```bash
git add src/forge/domain/operacao.py tests/domain/test_operacao.py
git commit -m "feat(studio): grafo explícito de dependências entre etapas"
```

### Task 2: Control plane e repositório com várias etapas

**Files:**
- Modify: `src/forge/services/control_plane.py:163-207` (`interrupt_orphan_stage`), `:241-320` (`request_resume`), `:322-399` (`request_retry_stage`)
- Modify: `src/forge/repositories/operacao.py:320-365` (`interrupt_expired`)
- Modify: `src/forge/services/worker.py:249-257` (`_orphan_running_stage` → lista) e a chamada em `run_once:161-171`
- Test: `tests/services/test_control_plane.py`, `tests/repositories/` (arquivo do `OperacaoRepository` existente), `tests/services/test_worker.py`

**Interfaces:**
- Consumes: `dependentes_de` (Task 1).
- Produces:
  - `ControlPlaneService.interrupt_orphan_stages(run_id: str, stage_ids: list[str]) -> Run | None`: substitui `interrupt_orphan_stage`. Marca `interrupted` cada id ainda `running`, um evento `run.interrupted` com `payload={"reason": "owner_lost", "stages": [...]}`. Manter `interrupt_orphan_stage(run_id, stage_id)` como atalho que chama a nova com `[stage_id]`.
  - `StudioWorker._orphan_running_stages(run_id) -> list[StageRun]`.

Montar os estados nos testes com `OperacaoRepository.save_stage` direto, como os testes atuais fazem.

- [ ] **Step 1: Write the failing tests**
  - `test_retry_audio_mantem_imagens`: run `completed` com artefato `image.png` corrente em IMAGENS. `request_retry_stage(AUDIO)` deixa IMAGENS `succeeded` e o artefato `is_current`. AUDIO, MONTAGEM e VALIDACAO ficam `invalidated`/`pending` como hoje. O payload de `stages.invalidated` é `["audio", "montagem", "validacao"]`.
  - `test_retry_imagens_mantem_audio`: o simétrico.
  - `test_retry_reseta_irma_parada`: run `failed` com IMAGENS `failed` e AUDIO `succeeded`. `request_retry_stage(AUDIO)` deixa IMAGENS `pending`, e `stages.invalidated` inclui `"imagens"`.
  - `test_resume_reseta_todas_as_paradas`: AUDIO `interrupted` + IMAGENS `paused`. `request_resume` deixa as duas `pending`, com progresso 0.
  - `test_interrupt_orphan_interrompe_todas_as_running`: AUDIO e IMAGENS `running`. `interrupt_orphan_stages(run, [a, i])` deixa as duas `interrupted` e a run `interrupted`, com um evento `run.interrupted` só.
  - `test_interrupt_expired_marca_todas_as_running`: run `running`, lease vencido, AUDIO e IMAGENS `running`, MONTAGEM `pending`. As duas ficam `interrupted` e MONTAGEM segue `pending`.
  - `test_interrupt_expired_preparing_so_a_primeira_pending`: run `preparing`, todas `pending`. Só PREPARACAO vira `interrupted` (regra atual preservada).
  - Em `test_worker.py`, `test_run_once_interrompe_todas_as_orfas`: duas `running` com lease do worker. `run_once()` devolve run `interrupted` e as duas etapas `interrupted`.

- [ ] **Step 2: Run** `uv run pytest tests/services/test_control_plane.py tests/repositories tests/services/test_worker.py -v` — Expected: os novos FAIL.

- [ ] **Step 3: Implement**
  - `request_retry_stage`: depois de `invalidate_from_stage`, resetar para `pending` (com os mesmos campos zerados que `request_resume` zera) toda etapa corrente fora de `dependentes_de(stage)` em `failed`/`paused`/`interrupted`. Juntá-las ao payload de `stages.invalidated`, na ordem `ETAPAS`.
  - `request_resume`: iterar todas as `paused`/`failed`/`interrupted`, não só `next(...)`.
  - `interrupt_expired`: para run em `RUNNING`/`PAUSING`/`VALIDATING`, coletar **todas** as etapas correntes em `running`/`pausing`. Para `PREPARING`, manter a primeira `pending`. Para `PAUSING` sem nenhuma `running`/`pausing`, manter a primeira `pending` (comportamento atual).
  - `run_once`: usa `_orphan_running_stages`. Se não vazia, `interrupt_orphan_stages`.

- [ ] **Step 4: Run** `uv run pytest tests/services tests/repositories tests/api -q` — Expected: PASS. Testes antigos que assumiam que retry do Áudio invalida Imagens são atualizados para o grafo (o comentário diz por quê).

- [ ] **Step 5: Commit** `fix(studio): retry, retomada e interrupção tratam várias etapas`

### Task 3: Seleção do grupo paralelo, chave e broker

**Files:**
- Create: `src/forge/domain/paralelismo.py`
- Modify: `src/forge/infrastructure/config.py` (campo `etapas_paralelas: bool = True` perto de `image_provider`)
- Modify: `src/forge/gpu/liberadores.py:487-506` (`montar_broker`)
- Test: `tests/domain/test_paralelismo.py`, `tests/gpu/` (teste existente de `montar_broker`), `tests/test_config.py`

**Interfaces:**
- Consumes: `DEPENDENCIAS` (Task 1).
- Produces:
  - `recursos_locais(stage: StageName, *, image_provider: str) -> frozenset[str]`: AUDIO → `{"tts"}`; IMAGENS → `frozenset()` se `image_provider == "codex"`, senão `{"imagem"}`; demais → `{"local"}`.
  - `etapas_prontas(stages: Sequence[StageRun]) -> list[StageRun]`: regra da spec §3 (vazio se alguma em `paused`/`pausing`/`failed`/`interrupted`/`invalidated`/`running`; senão as `pending` com todas as dependências `succeeded`, na ordem `ETAPAS`). Etapa sem `StageRun` corrente conta como não `succeeded`.
  - `grupo_paralelo(prontas: Sequence[StageRun], *, image_provider: str, ligado: bool) -> list[StageRun]`: sem `ligado`, `prontas[:1]`. Com `ligado`, o maior prefixo em que no máximo uma etapa tem `recursos_locais` não vazio.
  - `Seletor = Callable[[Sequence[StageRun]], list[StageRun]]`, alias usado pela Task 4.

- [ ] **Step 1: Write the failing tests** (`StageRun` montado com um helper local mínimo)
  - `test_recursos_locais`: AUDIO `{"tts"}` em ambos; IMAGENS vazio com codex e `{"imagem"}` com comfyui; MONTAGEM `{"local"}`.
  - `test_etapas_prontas_audio_e_imagens_depois_do_plano`: PREPARACAO..PLANO_MIDIA `succeeded`, o resto `pending`. Devolve `[AUDIO, IMAGENS]`.
  - `test_etapas_prontas_montagem_espera_as_duas`: AUDIO `succeeded`, IMAGENS `pending`. Devolve `[IMAGENS]`.
  - `test_etapas_prontas_vazia_com_etapa_parada_ou_rodando`: um caso para cada `failed`, `paused`, `interrupted`, `running`.
  - `test_grupo_codex_paralelo`: `grupo_paralelo([AUDIO, IMAGENS], image_provider="codex", ligado=True)` → as duas.
  - `test_grupo_comfy_e_sequencial`: com comfyui → `[AUDIO]`.
  - `test_grupo_desligado_e_sequencial`: codex com `ligado=False` → `[AUDIO]`.
  - `test_montar_broker_codex_imagem_sem_gpu`: com `image_provider="codex"`, `"imagem" in broker.sem_gpu`; com comfyui, não.
  - `test_config_etapas_paralelas_padrao_e_env`: padrão `True`; `FORGE_ETAPAS_PARALELAS=false` → `False`.

- [ ] **Step 2: Run** `uv run pytest tests/domain/test_paralelismo.py tests/gpu tests/test_config.py -v` — Expected: FAIL.

- [ ] **Step 3: Implement** o módulo puro (sem I/O, sem `Settings`), o campo de config e `sem_gpu.add("imagem")` em `montar_broker` quando `settings.image_provider == "codex"`, com comentário de uma linha dizendo por quê.

- [ ] **Step 4: Run** os mesmos testes — Expected: PASS.

- [ ] **Step 5: Commit** `feat(studio): seleção de etapas paralelas por recurso local`

### Task 4: Worker executa o grupo

**Files:**
- Modify: `src/forge/services/worker.py` (`__init__`, `run_once`, `_current_pending_stage` → grupo, `_finish_stage` dividido)
- Modify: `src/forge/services/studio.py:31-48` (`build_worker` injeta o seletor)
- Test: `tests/services/test_worker.py`, `tests/services/test_studio.py`

**Interfaces:**
- Consumes: `etapas_prontas`, `grupo_paralelo`, `Seletor` (Task 3); `_orphan_running_stages` (Task 2).
- Produces:
  - `StudioWorker.__init__(..., seletor: Seletor | None = None)`: `None` = `lambda prontas: list(prontas[:1])`.
  - `build_worker` passa `seletor=lambda prontas: grupo_paralelo(prontas, image_provider=settings.image_provider, ligado=settings.etapas_paralelas)`.
  - `StudioWorker._finalizar_etapa(context: StageContext, result: StageResult) -> StageRun | None`: só etapa e evento dela. Devolve `None` se o lease não é mais do worker.
  - `StudioWorker._finalizar_run(run_id: str, fechadas: list[tuple[StageContext, StageResult]]) -> Run`: pausa aceita, falha (primeira em ordem `ETAPAS`), checkpoint editorial e validação final, com as regras atuais.

Comportamento (spec §4 e §10):
- `run_once`: depois do tratamento de órfãs e do claim, `grupo = seletor(etapas_prontas(current_stages))`. Vazio devolve a run. `_pause_before_stage` uma vez, com a primeira do grupo. Executor ausente para qualquer etapa do grupo: evento `executor_missing` e devolve a run, como hoje, sem iniciar nenhuma.
- `_start_stage` para cada etapa, em ordem. Só a primeira pode aplicar pausa (ramo `PAUSING` de `_start_stage`). As seguintes chamam `_start_stage(run, stage, aplicar_pausa=False)`, para nunca existir etapa iniciada numa run já pausada. Uma pausa pedida nesse intervalo é aplicada no fim do grupo.
- Catálogo e projetor já filtram por etapa e `stage_run_id` (`services/catalogo.py:119-147`, `ChildEventProjector(stage_run_id=...)`). Nenhuma mudança neles.
- Um `LeaseHeartbeat` só. `cancel_event = heartbeat.ownership_lost` em todos os contextos. Grupo de 1 roda na thread atual (sem pool), para os testes atuais não mudarem de comportamento. Grupo de 2+ roda em `ThreadPoolExecutor(max_workers=len(grupo))`, e cada exceção do executor vira `StageResult(failure_code="executor_error", ...)` como hoje.
- Conforme cada future termina (`as_completed`), `_finalizar_etapa`. Pausa aceita no momento do fechamento faz `pausing → paused`; senão `succeeded`/`failed`.
- Depois de todas: se `ownership_lost` ou `not heartbeat.tick()`, `_run_after_ownership_loss`. Senão, `_finalizar_run`.
- `_finalizar_run`: se há pausa aceita e alguma etapa fechou `paused`, run → `paused`, lease `None`, comando `applied`, evento `run.paused` (`payload={"stages": [...]}`). Senão, se alguma falhou, run → `failed` com a falha da primeira em `ETAPAS`. Checkpoint editorial e validação seguem a lógica atual, que só se aplica a grupo de 1.

- [ ] **Step 1: Write the failing tests** (montar run com PREPARACAO..PLANO_MIDIA `succeeded` via repositório; seletor `lambda p: list(p)` injetado)
  - `test_grupo_roda_audio_e_imagens_ao_mesmo_tempo`: dois executores falsos com `threading.Barrier(2, timeout=5)` em `execute`. O teste passa só se os dois entrarem juntos. Ao fim, as duas `succeeded`, run `running`, eventos `stage.started` das duas antes de qualquer `stage.succeeded`.
  - `test_etapa_rapida_fecha_antes_da_lenta`: Imagens espera um `Event` que o teste só libera depois de ler (de outra thread, via `db`) Áudio `succeeded` e Imagens `running`.
  - `test_falha_de_uma_nao_cancela_a_irma`: Imagens devolve `failure_code="codex_usage_limit"`. Áudio espera um `Event` setado depois da falha e devolve sucesso. Resultado: AUDIO `succeeded`, IMAGENS `failed`, run `failed` com `failure_code == "codex_usage_limit"`.
  - `test_falha_dupla_usa_a_primeira_em_ordem`: as duas falham (Imagens termina antes). `run.failure_code` é o do Áudio.
  - `test_pausa_durante_grupo_so_pausa_run_no_fim`: Áudio, de dentro de `execute`, chama `control_plane.request_pause` e devolve sucesso. Imagens espera um `Event` e, antes de devolver, confere que a run segue com `lease_owner == "worker-a"`. Fim: AUDIO e IMAGENS `paused`, run `paused`, comando `applied` uma vez, um evento `run.paused`.
  - `test_perda_de_lease_cancela_o_grupo`: os executores observam `context.cancel_event` e esperam até ele setar. O teste expira o lease por outro caminho (outro `ControlPlaneService` reivindicando, ou `now` avançado como os testes de lease atuais fazem). `run_once` volta e as duas etapas ficam `interrupted`.
  - `test_seletor_padrao_e_sequencial`: sem `seletor`, só AUDIO roda no primeiro `run_once`; IMAGENS no segundo.
  - Em `test_studio.py`, `test_build_worker_injeta_seletor_paralelo`: com settings `image_provider="codex"`, `worker.seletor([AUDIO, IMAGENS])` devolve as duas.

- [ ] **Step 2: Run** `uv run pytest tests/services/test_worker.py tests/services/test_studio.py -v` — Expected: os novos FAIL; os 16 antigos PASS.

- [ ] **Step 3: Implement** conforme o bloco de comportamento acima. `_finish_stage` some (ou vira um wrapper fino de `_finalizar_etapa` + `_finalizar_run` para grupo de 1, se algum teste ou chamador externo o usa: `grep -rn "_finish_stage" src tests`).

- [ ] **Step 4: Run** `uv run pytest tests/services tests/api tests/executors -q` — Expected: PASS.

- [ ] **Step 5: Commit** `feat(studio): worker roda Áudio e Imagens em paralelo`

### Task 5: API e painel mostram as etapas correntes

**Files:**
- Modify: `src/forge/services/studio_query.py:18-23,54-64` (`RunSummary`, `_summary`)
- Modify: `src/forge/api/contracts.py:53-58` (`RunSummary`)
- Modify: `web/lib/contracts.ts:258` (tipo), `web/components/active-run.tsx:40-130`, `web/components/dashboard.tsx:270,371`, `web/components/history.tsx:101`
- Test: `tests/services/test_studio_query.py`, `tests/api/` (contrato), `web/lib/api.contract.test.ts`, `web/components/active-run.test.tsx`

**Interfaces:**
- Produces: `RunSummary.current_stages: list[StageName]` (todas as `running`, na ordem `ETAPAS`; vazio se nenhuma). `current_stage`: a primeira `running`, se houver; senão o cálculo atual (primeira não `succeeded`, ou VALIDACAO se `completed`). TS: `current_stages: StageName[]`.

- [ ] **Step 1: Write the failing tests**
  - `test_summary_current_stages_com_duas_running`: AUDIO e IMAGENS `running` → `current_stages == [AUDIO, IMAGENS]`, `current_stage == AUDIO`.
  - `test_summary_current_stage_sem_running_inalterado`: run `paused` com IMAGENS `paused` → `current_stages == []` e `current_stage` igual ao cálculo atual.
  - `active-run.test.tsx`: com `current_stages: ["audio", "imagens"]`, o texto da etapa corrente contém os rótulos das duas, unidos por " + " (rótulos de `stageStatus`). Com uma, igual ao atual.
  - `api.contract.test.ts`: fixture e tipo com `current_stages`.

- [ ] **Step 2: Run** `uv run pytest tests/services/test_studio_query.py tests/api -v` e `cd web && npx vitest run components/active-run.test.tsx lib/api.contract.test.ts` — Expected: FAIL.

- [ ] **Step 3: Implement.** No painel: `active-run` usa `current_stages.map(stageStatus).join(" + ")` quando houver duas ou mais, senão o caminho atual. `dashboard` e `history` usam o mesmo helper (`etapasCorrentes(run)`, criado em `web/components/active-run.tsx` ou `web/lib/`, à escolha do builder). `mapa-conteudo.ts` segue com `current_stage`.

- [ ] **Step 4: Run** os testes do Step 2 mais `cd web && npx vitest run` e `npx tsc --noEmit` — Expected: PASS.

- [ ] **Step 5: Commit** `feat(web): painel mostra etapas correntes em paralelo`

### Task 6: Aceite ponta a ponta e documentação

**Files:**
- Test: `tests/services/test_worker_acceptance.py` (ou `test_executors_acceptance.py`, onde o aceite com worker real e executores falsos já mora)
- Modify: `CLAUDE.md` (seção "Vídeo: broker, plano de mídia e manifesto")

- [ ] **Step 1: Write the test** `test_run_longa_audio_e_imagens_em_paralelo`: worker de `build_worker` com settings `image_provider="codex"` e `etapas_paralelas=True`, executores falsos para as 8 etapas (os do aceite atual). Os falsos de AUDIO e IMAGENS usam `Barrier(2)`. Chamar `run_once` até a run ficar `completed` (limite de 20 chamadas). Asserções: run `completed`; nos eventos, `stage.started` de IMAGENS vem antes de `stage.succeeded` de AUDIO; MONTAGEM começa depois dos dois `stage.succeeded`. Segunda variante com `etapas_paralelas=False`: ordem estritamente sequencial (sem `Barrier`).

- [ ] **Step 2: Run** `uv run pytest tests/services/test_worker_acceptance.py -v` — Expected: PASS (as Tasks 1–5 já entregam). Se falhar, corrigir na task dona e não no teste.

- [ ] **Step 3: Document** no CLAUDE.md, um parágrafo curto: o grafo `DEPENDENCIAS` substitui a ordem como dependência (retry de Áudio não invalida Imagens); etapas prontas rodam juntas quando no máximo uma usa recurso local (hoje Áudio + Imagens Codex); `FORGE_ETAPAS_PARALELAS=false` volta ao sequencial; falha de uma não cancela a irmã; pausa aplica quando o grupo fecha.

- [ ] **Step 4: Run** a suíte inteira `uv run pytest -q` e `cd web && npx vitest run` — Expected: PASS. Rodar também `uv run pytest tests/test_documentation.py -q`, se ele confere o CLAUDE.md.

- [ ] **Step 5: Commit** `test(studio): aceite de Áudio e Imagens em paralelo e docs`
