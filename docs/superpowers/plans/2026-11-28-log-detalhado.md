# Log detalhado: chamadas ao modelo e Atividade — Plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Toda chamada ao modelo feita numa etapa de run fica gravada inteira em `<run>/chamadas/`, aparece como evento leve `llm.call` na Atividade e pode ser lida no painel. As etapas `pesquisa`, `roteiro` e `plano_midia` passam a emitir progresso, e a Atividade ganha expansão, filtros e histórico.

**Architecture:** Um registrador por processo de etapa vive num `ContextVar`, instalado pelo entrypoint do filho. `invoke_structured`, `invoke_with_thinking` e as duas chamadas diretas da pesquisa passam por `registrar_chamada`, que grava o JSON e emite `llm.call` pelo `emit` da etapa. `com_wrapper`/`rotear` e os agentes de pesquisa e mídia emitem `stage.progress` pelo mesmo `ContextVar`. A API lê os arquivos; os eventos públicos ganham `stage`.

**Tech Stack:** Python 3.11+, LangGraph, FastAPI, SQLite, pytest; Next.js/React, vitest + Testing Library.

**Spec:** [docs/superpowers/specs/2026-11-28-log-detalhado-design.md](../specs/2026-11-28-log-detalhado-design.md)

## Global Constraints

- Prompt inteiro nunca entra em `events` nem no SSE; o payload de `llm.call` tem `previa` de no máximo 280 caracteres.
- Registrar é melhor esforço: qualquer falha do registro vira `logger.warning` e a chamada ao modelo segue intacta; exceção do modelo sempre chega a quem chamou.
- O conteúdo gravado passa por `Redactor(settings.secret_values())` ([services/redacao.py](../../../src/forge/services/redacao.py)) antes de ir ao disco.
- Sem registrador instalado (CLI, API, testes) nada é gravado nem emitido, e o comportamento atual não muda.
- Arquivo: `<run_dir>/chamadas/NNN-<etapa>-<slug>.json`, `NNN` com três dígitos, sem truncamento, sem sobrescrever (criação exclusiva, `FileExistsError` tenta o número seguinte).
- `structlog` com key=value, nunca f-string em chamada de log; nomes de domínio em português.
- Testes sem rede, com modelo falso.
- A árvore de trabalho já tem mudanças não commitadas e alheias a este plano (`repositories/operacao.py`, `services/control_plane.py`, `tests/services/test_control_plane.py`). Trabalhe num worktree/branch `feat/log-detalhado` a partir de `main` e nunca inclua esses arquivos nos commits.

## Review Focus

1. Modelo que levanta exceção (timeout, `llm_output_truncated`, parse error): a entrada é gravada com `desfecho: "erro"` e a exceção original sobe sem ser trocada. Teste na Task 2.
2. Etapa refeita ou run retomada com `chamadas/` já populada: a numeração continua depois do maior `NNN` existente e nada é sobrescrito. Teste na Task 1.
3. Resposta ou `parsed` que não serializa em JSON (objeto qualquer, `bytes`): a entrada grava `str(...)` em vez de falhar. Teste na Task 1.
4. Pasta da run sem permissão de escrita ou disco cheio: a chamada ao modelo devolve o resultado normalmente e só um aviso é logado. Teste na Task 1.
5. `chamada_id` malicioso na rota (`../`, `001/../../x`, id alfabético): 422 ou 404, nunca leitura fora de `<run>/chamadas/`. Teste na Task 5.

---

### Task 1: Registrador de chamadas e progresso

**Files:**
- Create: `src/forge/services/chamadas_modelo.py`
- Test: `tests/services/test_chamadas_modelo.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class RegistradorChamadas: run_dir: Path; etapa: str; tentativa_etapa: int; emit: Callable[..., None] | None; redactor: Redactor; provider: str | None`
  - `instalar_registrador(registrador: RegistradorChamadas) -> ContextManager[None]`
  - `registrador_atual() -> RegistradorChamadas | None`
  - `no_do_grafo(no: str, rodada: int | None) -> ContextManager[None]` — põe `no`/`rodada` num segundo `ContextVar`, restaura ao sair.
  - `registrar_chamada(model, mensagens, *, no: str | None = None, subfase: str | None = None, schema: str | None = None) -> ContextManager[ChamadaEmCurso]`
  - `class ChamadaEmCurso: def tentativa(self, max_tokens: int | None, raw: object) -> None; def concluir(self, raw: object, estruturado: object | None = None) -> None`
  - `emitir_progresso(mensagem: str, *, level: str = "info", **payload) -> None` — `kind="stage.progress"`; sem registrador ou sem `emit`, não faz nada.
  - `listar_chamadas(run_dir: Path) -> list[dict]` e `ler_chamada(run_dir: Path, chamada_id: str) -> dict` (usadas na Task 5; levantam `FileNotFoundError` e `ChamadaIlegivel(ValueError)`).

Regras que o código fixa:
- `no` da entrada: o do `no_do_grafo` ativo vence; senão o argumento `no`. `rodada` vem só do `no_do_grafo`.
- Slug do arquivo: `no` ou `subfase` ou `"chamada"`, minúsculo, `[a-z0-9_-]`, até 40 caracteres.
- Mensagens: `{"papel": "system"|"user"|"assistant", "conteudo": str}` a partir de `m.type` (`human`→`user`, `ai`→`assistant`); conteúdo não-string vira `json.dumps(..., ensure_ascii=False, default=str)`.
- `resposta`: `forge.llms.parsing._texto(raw)`; `raciocinio`: `forge.llms.model.extract_thinking(raw)` ou `None` (import tardio para não criar ciclo); `tokens`: `{"entrada": usage_metadata["input_tokens"], "saida": usage_metadata["output_tokens"]}` ou `None`; `modelo`: `response_metadata["model_name"]`, senão `model.model_name`/`model.model`; `provider`: `response_metadata["provider"]`, senão `registrador.provider`; `estruturado`: `model_dump(mode="json")` quando houver, senão o valor se serializar, senão `str(valor)`. Campo ausente = `null`.
- Exceção dentro do `with registrar_chamada(...)`: grava `desfecho="erro"`, `erro=f"{type(e).__name__}: {e}"`, emite `llm.call` com `level="error"` e relança a mesma exceção.
- Mensagem do evento: partes não nulas de `[no, subfase, f"{s:.0f} s", f"{tokens_saida:,}".replace(",", ".") + " tokens"]` unidas por `" · "`; erro acrescenta `"erro"`.
- Payload de `llm.call`: `chamada_id, arquivo` (relativo à run, com `/`), `etapa, no, subfase, rodada, provider, modelo, duracao_ms, tokens, desfecho, previa`.
- Entrada inteira passa por `registrador.redactor.clean` antes de `json.dump(..., ensure_ascii=False, indent=2)`. Todo o caminho de gravação/emissão fica num `try/except Exception` que loga `logger.warning("chamada_modelo_nao_registrada", etapa=..., no=..., erro=...)`.
- `listar_chamadas`: arquivos `NNN-*.json` ordenados por `int(NNN)`; cada item sem `mensagens/resposta/estruturado/raciocinio`, com `tamanhos: {campo: len(texto ou json)}`; arquivo ilegível é pulado com `logger.warning("chamada_ilegivel", arquivo=...)`. Pasta ausente → `[]`.
- `ler_chamada`: `chamada_id` deve casar `^\d{3,}$` (senão `ValueError`); procura `chamadas/{chamada_id}-*.json` por glob, nunca concatena texto do cliente num caminho.

- [ ] **Step 1: Escrever os testes que falham** em `tests/services/test_chamadas_modelo.py`, com um `raw = AIMessage(content="ok", usage_metadata={"input_tokens": 10, "output_tokens": 2210, "total_tokens": 2220}, response_metadata={"model_name": "m1", "provider": "claude", "finish_reason": "stop"})` e um `emit` que acumula numa lista:
  - `test_sem_registrador_nao_grava_nem_emite` — `tmp_path/"chamadas"` não existe após `registrar_chamada(...).concluir(raw)`.
  - `test_grava_entrada_completa` — com `instalar_registrador(etapa="roteiro", tentativa_etapa=2)` e `no_do_grafo("write", 1)`, `registrar_chamada(model, [SystemMessage("s"), HumanMessage("u")], no="ignorado", subfase="Gancho", schema="SecaoDraft")`: arquivo `chamadas/001-roteiro-write.json`; `entrada["no"] == "write"`, `["rodada"] == 1`, `["tentativa_etapa"] == 2`, `["mensagens"] == [{"papel": "system", "conteudo": "s"}, {"papel": "user", "conteudo": "u"}]`, `["tokens"] == {"entrada": 10, "saida": 2210}`, `["modelo"] == "m1"`, `["schema"] == "SecaoDraft"`, `["desfecho"] == "ok"`.
  - `test_emite_evento_leve` — um evento `kind == "llm.call"`, `payload["arquivo"] == "chamadas/001-roteiro-write.json"`, `"mensagens" not in payload`, `len(payload["previa"]) <= 280` com resposta de 1000 caracteres, `message` contém `"write · Gancho"` e `"2.210 tokens"`.
  - `test_numeracao_continua_sem_sobrescrever` — cria `chamadas/007-x-y.json` antes; a próxima chamada grava `008-...` e o arquivo `007` fica igual.
  - `test_erro_do_modelo_registrado_e_relancado` — `raise TimeoutError("lento")` dentro do `with`; `pytest.raises(TimeoutError)`; entrada com `desfecho == "erro"`, `erro == "TimeoutError: lento"`; evento com `level == "error"`.
  - `test_estruturado_nao_serializavel_vira_texto` — `concluir(raw, estruturado=object())` grava `estruturado` como `str`.
  - `test_falha_de_disco_nao_derruba` — `monkeypatch` de `os.replace` (ou da escrita) para levantar `OSError`; o `with` termina sem exceção e nenhum evento é emitido.
  - `test_redactor_limpa_segredo` — `Redactor(["sk-segredo"])`, mensagem com `"sk-segredo"`; arquivo contém `"[REDACTED]"` e não contém `"sk-segredo"`.
  - `test_emitir_progresso` — sem registrador: nada; com registrador: evento `kind == "stage.progress"`, payload com os kwargs.
  - `test_listar_e_ler` — duas chamadas gravadas; `listar_chamadas` devolve 2 itens em ordem, sem `mensagens`, com `tamanhos["resposta"] > 0`; `ler_chamada(run_dir, "002")["id"] == "002"`; `ler_chamada(run_dir, "../x")` levanta `ValueError`; `ler_chamada(run_dir, "099")` levanta `FileNotFoundError`; arquivo com `{` levanta `ChamadaIlegivel`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/services/test_chamadas_modelo.py -v`
Expected: FAIL (`ModuleNotFoundError: forge.services.chamadas_modelo`)

- [ ] **Step 3: Implementar `src/forge/services/chamadas_modelo.py`** com as interfaces e regras acima. Tempo com `time.monotonic()`; `inicio` em ISO UTC com segundos. Criação exclusiva: grava num temporário na mesma pasta e faz `os.link(tmp, final)` em laço que, em `FileExistsError`, incrementa o número; apaga o temporário no `finally`. Próximo número = maior `NNN` existente + 1.

- [ ] **Step 4: Rodar e ver passar**

Run: `uv run pytest tests/services/test_chamadas_modelo.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/forge/services/chamadas_modelo.py tests/services/test_chamadas_modelo.py
git commit -m "feat(log): registrador de chamadas ao modelo por etapa"
```

### Task 2: Ligar o registrador nas chamadas e no entrypoint

**Files:**
- Modify: `src/forge/llms/model.py` (`invoke_structured`, `invoke_with_thinking`)
- Modify: `src/forge/agents/research.py` (`_consultar_queries`, `_sintetizar`)
- Modify: `src/forge/executors/entrypoint.py` (`main`)
- Test: `tests/test_llm_model.py`, `tests/agents/test_research.py`, teste do entrypoint existente em `tests/executors/` (achar pelo `grep -rl "entrypoint" tests/executors`)

**Interfaces:**
- Consumes: `registrar_chamada`, `instalar_registrador`, `RegistradorChamadas`, `registrador_atual` (Task 1).

- `invoke_structured`: o laço inteiro fica dentro de `with registrar_chamada(model, messages, no=etapa, subfase=subfase, schema=getattr(schema, "__name__", None)) as chamada:`; depois de cada `invoke`, `chamada.tentativa(budget, raw)`; antes de `return parsed`, `chamada.concluir(raw, parsed)`. O `ProgressoLogger(...).log(... "_thinking")` só roda quando `registrador_atual() is None`.
- `invoke_with_thinking`: `model.invoke` dentro de `registrar_chamada(model, messages, no=etapa, subfase=subfase)`, `concluir(resp)`.
- `_consultar_queries`: `registrar_chamada(model, msgs, no="research", subfase="queries")`; `_sintetizar`: `subfase="sintese"`.
- `entrypoint.main`: depois de validar o snapshot e antes de `implementation.run`, monta `Settings()` dentro de `try` (falha → `Redactor([])` e `provider=None`, com `logger.warning`) e roda `implementation.run(snapshot, emit)` sob `instalar_registrador(RegistradorChamadas(run_dir=snapshot.run_dir, etapa=stage.value, tentativa_etapa=snapshot.attempt, emit=emit, redactor=..., provider=settings.provider))`.

- [ ] **Step 1: Testes que falham**
  - `tests/test_llm_model.py::test_invoke_structured_registra_tentativas` — modelo falso que devolve primeiro `finish_reason="length"` sem `parsed` e depois um `parsed` válido; com registrador instalado em `tmp_path`, um único arquivo com `len(entrada["tentativas"]) == 2`, `entrada["tentativas"][0]["max_tokens"] == 4000`, `[1]["max_tokens"] == 8000`, `entrada["estruturado"]` igual ao `parsed.model_dump(mode="json")`.
  - `tests/test_llm_model.py::test_invoke_structured_truncado_registra_erro` — sempre `length` com `ceiling_max_tokens=4000`; `pytest.raises(RuntimeError, match="llm_output_truncated")`; entrada com `desfecho == "erro"`.
  - `tests/test_llm_model.py::test_invoke_structured_sem_registrador_igual_a_antes` — sem registrador, `tmp_path` continua vazio.
  - `tests/agents/test_research.py::test_pesquisar_registra_queries_e_sintese` — `pesquisar` com modelo e acervo falsos (reusar os fixtures do arquivo) sob registrador; existe arquivo com `subfase == "queries"` e outro com `subfase == "sintese"`.
  - Teste do entrypoint: rodar `main` com um executor falso que chama `invoke_structured` com modelo falso; o stdout capturado tem uma linha JSON com `"kind": "llm.call"` e `run_dir/chamadas/001-<etapa>-*.json` existe.

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/test_llm_model.py tests/agents/test_research.py -k "registra or sem_registrador" -v`
Expected: FAIL

- [ ] **Step 3: Implementar** as quatro mudanças acima.

- [ ] **Step 4: Rodar e ver passar, mais a suíte dos módulos tocados**

Run: `uv run pytest tests/test_llm_model.py tests/agents tests/executors -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/forge/llms/model.py src/forge/agents/research.py src/forge/executors/entrypoint.py tests/test_llm_model.py tests/agents/test_research.py tests/executors
git commit -m "feat(log): grava toda chamada ao modelo das etapas"
```

### Task 3: Progresso do grafo do roteiro

**Files:**
- Create: `src/forge/orchestration/resumo_no.py`
- Modify: `src/forge/orchestration/graph.py` (`com_wrapper`, `rotear`)
- Test: `tests/orchestration/test_resumo_no.py`, teste de grafo existente em `tests/orchestration/`

**Interfaces:**
- Consumes: `no_do_grafo`, `emitir_progresso` (Task 1).
- Produces: `resumir_no(nome: str, entrada: dict, atualizacao: dict, destino: str | None) -> tuple[str, dict]` (mensagem, payload). Pura.

Mensagens que `resumir_no` fixa (`rodada = entrada.get("rounds", 0) + 1`):
- `tema` → `"tema · {tema}"`, payload `{tema}`.
- `research` → `"research · {n} passagens"` + `" · dirigida"` quando `entrada.get("pedido")`; payload `{passagens, dirigida}`.
- `plan` → `"plan · eixo {eixo or 'nenhum'}"`; payload `{tese, eixo}`.
- `write` com `destino == "research"` → `"write · falta pesquisa: {pedido[:120]}"`; senão `"write r{rodada} · {secoes} seções · {palavras} palavras"` (palavras = soma de `len(secao.conteudo.split())`); payload `{secoes, palavras, falta_pesquisa}`.
- `review` → `"review r{rodada} · aprovado"` ou `"review r{rodada} · reprovado · {k} notas"` + `" ({secoes citadas, únicas, em ordem})"` quando houver + `" · {v} a verificar"` quando `verificar`; payload `{aprovado, notas, secoes, verificar}`.
- Nome desconhecido → `"{nome} · concluído"`, payload `{}`.

`com_wrapper.wrapped`: chama `fn` dentro de `no_do_grafo(nome, rodada)`; antes, `emitir_progresso(f"{nome} · início", no=nome, fase="inicio", rodada=rodada, passos=state.get("passos", 0))`; depois, `emitir_progresso(mensagem, no=nome, fase="fim", rodada=rodada, **payload)`. O `resumir_no` fica num `try` (falha vira `logger.warning` e a mensagem genérica). `rotear`: antes de cada `return`, `emitir_progresso(f"rotear → {destino_legivel}", no="rotear", destino=..., motivo=...)`, com `destino_legivel = "fim"` para `END` e `motivo` em `{"orcamento", "sem_review", "verificar", "aprovado", "max_rodadas", "revisar"}`.

- [ ] **Step 1: Testes que falham**
  - `test_resumo_review_reprovado` — `ReviewResult(aprovado=False, notas=[Nota(dimensao="d", problema="p", sugestao="s", secao="Gancho"), Nota(..., secao="Espelho"), Nota(..., secao="Gancho")], verificar=["x"])`, `entrada={"rounds": 1}` → `"review r2 · reprovado · 3 notas (Gancho, Espelho) · 1 a verificar"`.
  - `test_resumo_write_handoff` — `destino="research"`, `atualizacao={"pedido": "falta dado"}` → `"write · falta pesquisa: falta dado"`.
  - `test_resumo_research_dirigida` — `entrada={"pedido": "p"}`, `atualizacao={"research_passages": [1, 2, 3]}` → `"research · 3 passagens · dirigida"`.
  - No teste de grafo existente com modelo roteirizado: sob registrador com `emit` coletor, os `stage.progress` incluem `("plan", "inicio")`, `("plan", "fim")`, `("write", "fim")`, `("review", "fim")` e um `rotear` com `motivo == "aprovado"`; e cada arquivo de `chamadas/` gravado no nó `write` tem `no == "write"` e `rodada == 1`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/orchestration -v`
Expected: FAIL nos testes novos

- [ ] **Step 3: Implementar** `resumo_no.py` e as mudanças em `graph.py`.

- [ ] **Step 4: Rodar e ver passar**

Run: `uv run pytest tests/orchestration tests/executors -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/forge/orchestration tests/orchestration
git commit -m "feat(log): progresso por nó do grafo do roteiro"
```

### Task 4: Progresso da pesquisa e do plano de mídia

**Files:**
- Modify: `src/forge/agents/research.py` (`pesquisar`, `_julgar_e_registrar`)
- Modify: `src/forge/agents/midia.py` (laço por seção que chama `propor_beats`)
- Test: `tests/agents/test_research.py`, `tests/agents/test_midia.py`

**Interfaces:**
- Consumes: `emitir_progresso` (Task 1).

Mensagens:
- Depois de `colher_por_query`, uma por query: `"acervo · {query[:80]} · {n} passagens"`, payload `{query, passagens}`.
- Juiz com veredito: `"juiz · {aprovadas}/{recebidas} aprovadas"`, payload `{recebidas, aprovadas}`; juiz que falhou: `level="warning"`, `"juiz falhou · pool mantido"`, payload `{recebidas, erro}`.
- Mídia, por seção: antes de `propor_beats`, `"beats · {secao} · início"`; depois, `"beats · {secao} · {n} beats"`, payload `{secao, beats}`.

- [ ] **Step 1: Testes que falham**
  - `tests/agents/test_research.py::test_pesquisar_emite_progresso_por_query_e_juiz` — duas queries roteirizadas, acervo falso com 2 e 0 passagens; mensagens contêm `"acervo · <q1> · 2 passagens"`, `"acervo · <q2> · 0 passagens"` e uma linha que começa com `"juiz · "`.
  - `tests/agents/test_research.py::test_juiz_que_falha_emite_aviso` — juiz que levanta; um `stage.progress` com `level == "warning"`.
  - `tests/agents/test_midia.py::test_planejar_midia_emite_progresso_por_secao` — roteiro de 2 seções; 4 eventos `beats · ...`, o segundo de cada par com `payload["beats"] == len(beats da seção)`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/agents/test_research.py tests/agents/test_midia.py -k "progresso or aviso" -v`
Expected: FAIL

- [ ] **Step 3: Implementar** os `emitir_progresso` nos pontos acima.

- [ ] **Step 4: Rodar e ver passar**

Run: `uv run pytest tests/agents -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/forge/agents/research.py src/forge/agents/midia.py tests/agents
git commit -m "feat(log): progresso da pesquisa e do plano de mídia"
```

### Task 5: Etapa nos eventos e rotas de chamadas

**Files:**
- Modify: `src/forge/domain/operacao.py` (`Event`)
- Modify: `src/forge/repositories/eventos.py` (`page`, `after`, `_event_from_row`)
- Modify: `src/forge/api/sse.py` (`_EVENT_FIELDS`)
- Create: `src/forge/api/routes/chamadas.py`
- Modify: `src/forge/api/app.py` (incluir o router com `prefix="/api"`)
- Test: `tests/api/test_events.py`, `tests/repositories/` (teste de eventos existente), `tests/api/test_chamadas.py`

**Interfaces:**
- Consumes: `listar_chamadas`, `ler_chamada`, `ChamadaIlegivel` (Task 1).
- Produces:
  - `Event.stage: str | None = None`; todo evento lido por `page`/`after` traz o `stage` do `stage_run` (`LEFT JOIN stage_runs`), `None` sem `stage_run_id`. Colunas da query qualificadas (`events.id`, `events.run_id`).
  - `GET /api/runs/{run_id}/chamadas` → `list[dict]` de `listar_chamadas`.
  - `GET /api/runs/{run_id}/chamadas/{chamada_id}` → `dict` de `ler_chamada`.
  - Ambas: `chamadas_router = APIRouter(dependencies=[Depends(autorizar_producao)])`, `canal_da_run(request, run_id)` no começo (404 para run inexistente ou de outro canal), `run_dir = Path(settings.studio_runs_dir) / run_id`, chamada a disco em `asyncio.to_thread`. Erros: `ValueError` → 422 (`validation_error("chamada_id")`), `FileNotFoundError` → `not_found("chamada", chamada_id)`, `ChamadaIlegivel` → `HTTPException(409, detail="chamada_ilegivel")`.

- [ ] **Step 1: Testes que falham**
  - Repositório: evento com `stage_run_id` de um `stage_run` `roteiro` → `after(0)[0].stage == "roteiro"`; evento sem `stage_run_id` → `stage is None`; `after(..., canal_id=...)` continua filtrando.
  - `tests/api/test_events.py::test_event_history_traz_stage` — `GET /api/runs/{id}/events` com o evento `run.queued` (sem stage) devolve `items[0]["stage"] is None`.
  - `tests/api/test_chamadas.py` (montar run como em `test_events.py::test_event_history_empty` e gravar arquivos em `settings.studio_runs_dir / run_id / "chamadas"`):
    - `test_lista_vazia_sem_pasta` → 200, `[]`.
    - `test_lista_sem_conteudo` → 2 itens, sem chave `mensagens`.
    - `test_detalhe` → `GET .../chamadas/001` devolve `mensagens`.
    - `test_detalhe_inexistente` → 404.
    - `test_id_invalido` → `GET .../chamadas/abc` → 422; `.../chamadas/..%2F..%2Fx` → 404 ou 422, nunca 200.
    - `test_ilegivel` → arquivo `001-x.json` com `{` → 409.
    - `test_run_de_outro_canal` → 404 (copiar o padrão de `tests/api/test_isolamento_canal.py`).

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/api/test_events.py tests/api/test_chamadas.py tests/repositories -v`
Expected: FAIL nos testes novos

- [ ] **Step 3: Implementar** o campo, as queries, `_EVENT_FIELDS` e o router.

- [ ] **Step 4: Rodar e ver passar**

Run: `uv run pytest tests/api tests/repositories -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/forge/domain/operacao.py src/forge/repositories/eventos.py src/forge/api tests/api tests/repositories
git commit -m "feat(api): etapa nos eventos e rotas das chamadas ao modelo"
```

### Task 6: Atividade detalhada no painel

**Files:**
- Modify: `web/lib/contracts.ts` (`StudioEvent.stage?: string | null`; tipos `ChamadaResumo`, `ChamadaModelo`)
- Modify: `web/lib/api.ts` (`listRunEvents`, `listChamadas`, `getChamada`)
- Modify: `web/components/activity-dock.tsx`
- Modify: `web/components/dashboard.tsx` (estado da chamada aberta, `loadHistory`, render de `ChamadaDetalhe` da Task 7)
- Modify: `web/app/globals.css` (estilos de linha expandida e filtros, junto dos `.log-*` existentes)
- Test: `web/components/activity-dock.test.tsx` (criar se não existir), `web/lib/api.test.ts`

**Interfaces:**
- Produces (`web/lib/api.ts`):
  - `listRunEvents(runId: string, beforeId?: number, baseUrl?): Promise<{ items: StudioEvent[]; next_before_id: number | null }>` — `GET /api/runs/{id}/events?limit=200[&before_id=]`.
  - `listChamadas(runId: string, baseUrl?): Promise<ChamadaResumo[]>`, `getChamada(runId: string, chamadaId: string, baseUrl?): Promise<ChamadaModelo>`.
  - `ChamadaResumo` = campos do JSON da spec sem `mensagens/resposta/estruturado/raciocinio`, mais `tamanhos: Record<string, number>`; `ChamadaModelo` = entrada completa (`mensagens: {papel: "system" | "user" | "assistant"; conteudo: string}[]`, `resposta`, `estruturado`, `raciocinio`, `tentativas`, `schema`).
- `ActivityDock` ganha props opcionais `onOpenChamada?: (runId: string, chamadaId: string) => void` e `loadHistory?: (runId: string) => Promise<StudioEvent[]>`.

Comportamento:
- Linha mostra `e.stage` (quando houver) antes do `kind`.
- Clique na linha (ou Enter/Espaço; `aria-expanded`) alterna a expansão: payload em lista `chave: valor` (valor objeto/array em `JSON.stringify(v, null, 2)` num `<pre>`). Linha `llm.call` expandida mostra `payload.previa` e o botão **Ver chamada**, que chama `onOpenChamada(e.run_id, payload.chamada_id)`.
- Filtros (`<select>` com rótulo): Etapa = "Todas" + etapas distintas presentes nos eventos; Nível = "Tudo" | "Avisos e erros" (`warn`, `warning`, `error`). Aplicados depois do escopo "Em foco" e antes do corte de 120.
- `item.planned` consecutivos do mesmo `stage_run_id` viram uma linha `"{n} itens planejados"` que expande para listar as mensagens.
- Ao entrar em "Em foco" com `loadHistory`, busca uma vez por run e mescla por `id` com os eventos do SSE. O dashboard implementa `loadHistory` paginando `listRunEvents` até `next_before_id === null` ou 1000 eventos.

- [ ] **Step 1: Testes que falham** (`activity-dock.test.tsx`):
  - `expande linha e mostra payload` — evento com `payload: {query: "q"}`; após clique, aparece `query` e `q`.
  - `llm.call abre chamada` — evento `kind: "llm.call"`, `payload: {chamada_id: "003", previa: "Você já..."}`; expandir, clicar **Ver chamada** → `onOpenChamada` chamado com `("r1", "003")`.
  - `filtra por nível` — um `info` e um `error`; escolher "Avisos e erros" deixa só o de erro.
  - `filtra por etapa` — eventos `stage: "roteiro"` e `stage: "audio"`; escolher `roteiro` deixa um.
  - `agrupa item.planned` — 5 `item.planned` seguidos do mesmo `stage_run_id` → texto `5 itens planejados`, uma linha.
  - `completa histórico em foco` — `loadHistory` resolve com um evento antigo de `id: 1`; após clicar "Em foco", o evento aparece; `loadHistory` chamado uma vez.
  - `api.test.ts`: `listRunEvents("r 1", 50)` chama URL com `runs/r%201/events?limit=200&before_id=50`; `getChamada("r1", "003")` chama `.../runs/r1/chamadas/003`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `cd web && npx vitest run components/activity-dock.test.tsx lib/api.test.ts`
Expected: FAIL

- [ ] **Step 3: Implementar** tipos, funções de API, dock e a ligação no dashboard.

- [ ] **Step 4: Rodar e ver passar, mais a suíte web**

Run: `cd web && npx vitest run && npx tsc --noEmit`
Expected: PASS, sem erro de tipo

- [ ] **Step 5: Commit**

```bash
git add web/lib web/components/activity-dock.tsx web/components/activity-dock.test.tsx web/components/dashboard.tsx web/app/globals.css
git commit -m "feat(web): Atividade com etapa, expansão, filtros e histórico"
```

### Task 7: Aba Chamadas e detalhe da chamada

**Files:**
- Create: `web/components/chamada-detalhe.tsx`, `web/components/chamadas-run.tsx`
- Modify: `web/components/run-outputs.tsx` (aba `chamadas` em `TABS`/`OutputTab`)
- Modify: `web/components/dashboard.tsx` (renderizar `ChamadaDetalhe` para a chamada aberta pela Atividade)
- Modify: `web/app/globals.css`
- Test: `web/components/chamada-detalhe.test.tsx`, `web/components/chamadas-run.test.tsx`, `web/components/run-outputs.test.tsx`

**Interfaces:**
- Consumes: `listChamadas`, `getChamada`, `ChamadaResumo`, `ChamadaModelo` (Task 6).
- Produces:
  - `ChamadaDetalhe({ runId, chamadaId, onClose }: { runId: string; chamadaId: string; onClose: () => void })` — `<dialog>` modal (`showModal` quando disponível; Esc fecha). Carrega com `getChamada`. Cabeçalho: etapa, nó, subfase, rodada, provider/modelo, duração, tokens, desfecho, erro, tentativas. Seções `<details>`: Sistema (mensagens `system`), Usuário (`user`, cada uma), Resposta, Estruturado (`JSON.stringify(v, null, 2)`), Raciocínio. Seção vazia não aparece. Cada seção com botão **Copiar** (`navigator.clipboard.writeText`). Texto em `<pre>` com `white-space: pre-wrap`. Erro de carga: mensagem legível com o status HTTP.
  - `ChamadasRun({ runId }: { runId: string })` — lista de `listChamadas` agrupada por `etapa`, linha com `no · subfase`, rodada, duração, tokens de saída e desfecho; clique abre `ChamadaDetalhe`. Vazia: "Nenhuma chamada ao modelo registrada nesta execução." (runs antigas não têm a pasta).
- Aba `chamadas` com rótulo "Chamadas" e sem contador (a lista só é buscada quando a aba abre).

- [ ] **Step 1: Testes que falham**
  - `chamada-detalhe.test.tsx`: com `getChamada` falso devolvendo mensagens `system` e `user`, `resposta: "r"`, `raciocinio: null` → aparecem "Sistema", "Usuário", "Resposta"; não aparece "Raciocínio"; clicar **Copiar** em Resposta chama `clipboard.writeText("r")`; status 409 mostra mensagem com `409`.
  - `chamadas-run.test.tsx`: duas chamadas em `roteiro` e uma em `pesquisa` → dois grupos; clicar numa linha abre o diálogo; lista vazia mostra o texto de vazio.
  - `run-outputs.test.tsx`: existe aba "Chamadas"; ao clicar, `ChamadasRun` é renderizado.

- [ ] **Step 2: Rodar e ver falhar**

Run: `cd web && npx vitest run components/chamada-detalhe.test.tsx components/chamadas-run.test.tsx components/run-outputs.test.tsx`
Expected: FAIL

- [ ] **Step 3: Implementar** os dois componentes, a aba e a ligação no dashboard.

- [ ] **Step 4: Rodar e ver passar**

Run: `cd web && npx vitest run && npx tsc --noEmit`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add web/components web/app/globals.css
git commit -m "feat(web): aba Chamadas e detalhe de cada chamada ao modelo"
```

### Task 8: Documentação e verificação ponta a ponta

**Files:**
- Modify: `CLAUDE.md` (subseção curta "Log detalhado" dentro de "Vídeo: broker, plano de mídia e manifesto" ou logo depois: registrador, pasta `chamadas/`, `llm.call`, `stage.progress` do grafo, rotas, aba Chamadas)
- Test: suíte inteira

- [ ] **Step 1: Escrever a subseção** no `CLAUDE.md`, no tom das existentes (português, com links para os arquivos novos).

- [ ] **Step 2: Rodar a suíte inteira**

Run: `uv run pytest -q` e `cd web && npx vitest run && npx tsc --noEmit`
Expected: tudo PASS (`tests/test_documentation.py` incluso)

- [ ] **Step 3: Verificação no painel** (sem produção: API e web de dev contra uma base de teste, ver `.claude/launch.json`): rodar uma run curta com o provider de teste habitual; confirmar no navegador que a Atividade mostra `stage.progress` do `roteiro` e linhas `llm.call`, que **Ver chamada** abre o detalhe com prompt e resposta, e que a aba Chamadas lista as chamadas. Screenshot como prova.

- [ ] **Step 4: Commit**

```bash
git add CLAUDE.md
git commit -m "docs: log detalhado de chamadas e Atividade"
```
