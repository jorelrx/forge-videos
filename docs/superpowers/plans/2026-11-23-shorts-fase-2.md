# Shorts — Fase 2: propostas e Short derivado

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A partir de uma run longa concluída, o criador pede 5 propostas de Short e aprova as que quer. Cada proposta aprovada vira uma run de Short na fila, escrita a partir da proposta e das passagens já julgadas do longo.

**Architecture:**
- Propostas e lotes ficam em duas tabelas novas.
- A geração roda como `BackgroundTask` da API, no padrão da análise do Board, e toma o slot `llm` do broker quando o provider é `lm-studio`.
- Aprovar uma proposta cria a run pelo `ControlPlaneService.enfileirar`, na mesma transação que marca a proposta. O snapshot leva `formato: "short"`, `origem_run_id`, `origem_tema`, `proposta_short` e o `fluxo_geracao` herdado.
- O derivado é reconhecido por `RunSnapshot.proposta_short`, nunca por formato. Em run derivada:
  - a pesquisa copia o pool da run de origem;
  - o roteiro recebe a proposta como diretriz;
  - o gate aceita a referência ao longo só no Fecho.

**Tech Stack:** Python 3.12, Pydantic v2, SQLite (migrations próprias), FastAPI BackgroundTasks, Next.js + Vitest.

**Spec:** `docs/superpowers/specs/2026-11-23-shorts-design.md` (seções 1, 3, 4, 5 e 9)

**Depende de:** Fase 1 (`docs/superpowers/plans/2026-11-23-shorts-fase-1.md`), já no branch.

## Global Constraints

- Toda run longa e toda run de Short do zero continuam idênticas. A suíte da Fase 1 passa sem mudar nenhuma expectativa de teste.
- Somente uma run longa (`perfil.formato == "longo"`) com status `completed` oferece propostas. Qualquer outra recebe 409 `run_inelegivel_shorts`.
- Cada lote tem até 5 propostas. Uma proposta é aprovada no máximo uma vez: aprovar de novo devolve a mesma run, sem criar outra.
- Um lote nunca é apagado. Quando o `sha256` de `video/roteiro.json` da run longa muda, ele aparece como `desatualizado` e suas propostas ainda não aprovadas não podem mais ser aprovadas (409 `lote_desatualizado`).
- A pesquisa do derivado nunca chama o acervo. Buscas dirigidas durante o roteiro (`falta_pesquisa` ou `verificar` do revisor) continuam permitidas, como no longo.
- O derivado herda o `fluxo_geracao` do snapshot da run longa.
- No derivado, a referência ao vídeo completo só aparece no Fecho. O gate usa `permite_referencia_longo_no_fecho=True`.
- Logs com `structlog`, em pares chave=valor, sem f-string. Textos de interface e de prompt em português.

## Review Focus

1. **Dois cliques em "Gerar propostas".** O segundo pedido não abre outro lote enquanto um está em `gerando`: devolve 409 `lote_em_andamento`. Teste na Task 3.
2. **API reiniciada no meio da geração.** O lote preso em `gerando` vira `falhou` na subida, como `liberar_analises_orfas` faz no Board. Teste na Task 3.
3. **Proposta cuja fonte não está na pesquisa da run.** É descartada com motivo. Se todas caem, o lote falha com mensagem clara e a run longa não muda. Teste na Task 2.
4. **A run de origem sumiu do disco antes de o Short rodar.** A etapa de pesquisa falha com `origem_indisponivel` (classe `USER`, sem retry automático) em vez de pesquisar no acervo. Teste na Task 5.
5. **Aprovar uma proposta, depois aprovar ela e outra juntas.** Sai exatamente uma run nova, para a segunda; a primeira devolve a run que já existe. Teste na Task 4.

---

### Task 1: Modelo de proposta e validação por código

**Files:**
- Create: `src/forge/domain/shorts.py`
- Test: `tests/domain/test_shorts.py`

**Interfaces:**
- Produces:
  - `class TrechoBase(BaseModel)`: `secao: str`, `trecho: str`
  - `class PropostaShort(BaseModel)`: `gancho: str`, `ideia: str`, `trecho_base: TrechoBase`, `fontes: list[str]` (mínimo 1)
  - `class PropostasShortDraft(BaseModel)`: `propostas: list[PropostaShort]`. É a saída estruturada do modelo.
  - `class Descarte(BaseModel)`: `indice: int`, `codigo: str`, `motivo: str`
  - `validar_propostas(propostas: list[PropostaShort], roteiro: Roteiro, caminhos: set[str]) -> tuple[list[PropostaShort], list[Descarte]]`

Regras de `validar_propostas`:
- `trecho_base.secao` é canonizada com `canonizar_nome` (arquitetura longa).
- O `trecho` existe literalmente no `conteudo` da seção, comparado com espaços normalizados. Senão: `trecho_inexistente`.
- Toda fonte está em `caminhos`. Senão: `fonte_inexistente`.
- O `gancho` passa pelo mesmo regex de preâmbulo do gate (`_PREAMBULO` de `qualidade_roteiro`, exposto como público) e pelo `_REFERENCIA_LONGO` da Fase 1. Senão: `gancho_invalido`.
- Duas propostas com o mesmo `trecho_base` (mesma seção e mesmo trecho normalizado): a segunda cai com `trecho_repetido`.
- Mais de 5 válidas: as excedentes caem com `excedente`.

- [ ] **Step 1: Write the failing tests**

```python
def test_proposta_valida_passa(roteiro_longo, caminhos): ...
def test_trecho_inexistente_descarta(roteiro_longo, caminhos):
    validas, descartes = validar_propostas([_proposta(trecho="frase que não está lá")], roteiro_longo, caminhos)
    assert validas == [] and descartes[0].codigo == "trecho_inexistente"
def test_fonte_fora_da_pesquisa_descarta(...): assert descartes[0].codigo == "fonte_inexistente"
def test_gancho_com_saudacao_ou_video_descarta(...):  # "Olá, pessoal" e "No vídeo completo..."
def test_trecho_repetido_descarta_o_segundo(...)
def test_secao_com_acento_canoniza(...):  # secao="Tensão" casa com "Tensao"
def test_maximo_cinco(...): assert len(validas) == 5 and descartes[-1].codigo == "excedente"
```

- [ ] **Step 2: Run** `uv run pytest tests/domain/test_shorts.py -v`. Expected: FAIL (`ModuleNotFoundError`).
- [ ] **Step 3: Implement** os modelos e `validar_propostas`. Renomeie `_PREAMBULO` e `_REFERENCIA_LONGO` para nomes públicos em `qualidade_roteiro.py` e atualize quem usa.
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(shorts): proposta de Short e validação por código`

---

### Task 2: Agente de propostas

**Files:**
- Create: `src/forge/agents/propostas_short.py`, `src/forge/prompts/propostas_short.md`
- Test: `tests/agents/test_propostas_short.py`

**Interfaces:**
- Consumes: Task 1
- Produces:
  - `class ResultadoPropostas(BaseModel)`: `propostas: list[PropostaShort]`, `descartes: list[Descarte]`
  - `class SemPropostaValida(RuntimeError)`: carrega os `descartes`
  - `propor_shorts(model, roteiro: Roteiro, bundle: ResearchBundle, *, run_dir: Path | None = None) -> ResultadoPropostas`

Comportamento:
- Uma chamada `invoke_structured(model, PropostasShortDraft, ...)` com o prompt `propostas_short`. O prompt recebe:
  - o roteiro renderizado por seção;
  - o `brief` da pesquisa;
  - a lista de passagens (`path`, título e trecho), no formato de `_fmt_passagens` em `agents/write.py`.
- Valida com `validar_propostas`. Se sobrarem menos de 5 válidas, faz **uma** nova chamada. Ela recebe os achados (código e motivo por índice) e pede só a quantidade que falta, sem repetir trechos já usados. O resultado também é validado, e a validação conta as propostas já aceitas para `trecho_repetido` e `excedente`.
- Nenhuma válida no fim: levanta `SemPropostaValida`.
- Use `subfase="propostas_short"` e `etapa` no padrão dos outros agentes, para que a saída bruta caia no `run_dir`.
- O prompt (português, no estilo de `embalagem.md`) pede 5 ideias. Cada ideia:
  - é uma só e se sustenta sem o longo;
  - tem um gancho de uma frase com tensão, sem saudação e sem citar vídeo;
  - tem um `trecho_base` copiado literalmente de uma seção;
  - tem `fontes` tiradas apenas da lista de passagens.

- [ ] **Step 1: Write the failing tests**

```python
def test_cinco_validas_numa_chamada(fake_model_propostas): assert fake.chamadas == 1 and len(r.propostas) == 5
def test_nova_tentativa_recebe_achados(fake_model_propostas):
    # 1ª resposta: 3 válidas + 2 com fonte inexistente; 2ª: 2 válidas
    assert fake.chamadas == 2 and "fonte_inexistente" in fake.prompts[1] and len(r.propostas) == 5
def test_sobra_menos_de_cinco_mostra_o_que_sobrou(...): assert len(r.propostas) == 3 and len(r.descartes) >= 2
def test_nenhuma_valida_levanta(...): with pytest.raises(SemPropostaValida): ...
def test_prompt_tem_placeholders_preenchidos(): ...  # format() sem KeyError
```

- [ ] **Step 2: Run** `uv run pytest tests/agents/test_propostas_short.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(shorts): agente de propostas de Short`

---

### Task 3: Persistência de lotes e propostas

**Files:**
- Modify: `src/forge/repositories/migrations.py` (`LATEST_SCHEMA_VERSION = 10`, tabelas novas, passo de migração 9 → 10)
- Create: `src/forge/repositories/shorts.py`
- Modify: `src/forge/api/app.py` (liberar lotes órfãos na subida)
- Test: `tests/repositories/test_shorts.py`, o teste de migração existente em `tests/repositories/`

**Interfaces:**
- Consumes: `PropostaShort`, `Descarte` (Task 1)
- Produces:
  - Tabela `shorts_lotes`:
    - `id TEXT PK`, `run_id TEXT NOT NULL REFERENCES runs(id)`
    - `status TEXT NOT NULL CHECK(status IN ('gerando','pronto','falhou'))`
    - `roteiro_sha256 TEXT NOT NULL`
    - `descartes_json TEXT NOT NULL DEFAULT '[]'`, `erro TEXT`
    - `criado_em TEXT NOT NULL`, `concluido_em TEXT`
  - Tabela `shorts_propostas`:
    - `id TEXT PK`, `lote_id TEXT NOT NULL REFERENCES shorts_lotes(id)`
    - `indice INTEGER NOT NULL`, `proposta_json TEXT NOT NULL`
    - `status TEXT NOT NULL CHECK(status IN ('proposta','aprovada','descartada'))`
    - `short_run_id TEXT REFERENCES runs(id)`
    - `UNIQUE(lote_id, indice)`
  - Índice em `shorts_lotes(run_id)` e índice único parcial em `shorts_lotes(run_id) WHERE status = 'gerando'`.
  - `class LoteEmAndamento(ValueError)`
  - `class ShortsRepository`, com `__init__(self, db: Database)` e os métodos:
    - `reservar_lote(run_id: str, roteiro_sha256: str) -> str`: levanta `LoteEmAndamento` se já há um `gerando`.
    - `concluir_lote(lote_id: str, propostas: list[PropostaShort], descartes: list[Descarte]) -> None`
    - `falhar_lote(lote_id: str, erro: str, descartes: list[Descarte] = ()) -> None`
    - `listar(run_id: str) -> list[LoteView]`: mais recente primeiro.
    - `aprovar(conn, proposta_ids: list[str], criar_run: Callable[[PropostaShort], str]) -> dict[str, str]` (proposta_id → short_run_id). Roda na transação do chamador. Proposta já `aprovada` devolve o `short_run_id` existente sem chamar `criar_run`. Proposta `descartada` levanta `ValueError`.
    - `descartar(proposta_ids: list[str]) -> None`: só afeta propostas em `proposta`.
    - `liberar_lotes_orfaos(db) -> int` (função de módulo): todo lote em `gerando` vira `falhou` com `erro="interrompido"`.
  - `class PropostaView(BaseModel)`: `id`, `indice`, `proposta: PropostaShort`, `status`, `short_run_id: str | None`
  - `class LoteView(BaseModel)`: `id`, `run_id`, `status`, `roteiro_sha256`, `descartes: list[Descarte]`, `erro: str | None`, `criado_em`, `concluido_em`, `propostas: list[PropostaView]`

- [ ] **Step 1: Write the failing tests**

```python
def test_migracao_9_para_10_cria_tabelas(db_v9): ...  # siga o padrão do teste de migração existente
def test_segundo_lote_gerando_recusa(repo): repo.reservar_lote("r1", "a"); with pytest.raises(LoteEmAndamento): repo.reservar_lote("r1", "a")
def test_lote_concluido_libera_novo(repo): ...
def test_aprovar_e_idempotente(repo, db):
    ids = {}
    with db.transaction(immediate=True) as conn: ids = repo.aprovar(conn, [p1], criar_run=lambda p: "s1")
    with db.transaction(immediate=True) as conn: again = repo.aprovar(conn, [p1, p2], criar_run=fake_criar)
    assert again[p1] == "s1" and fake_criar.chamadas == 1
def test_aprovar_descartada_recusa(repo, db): ...
def test_orfaos_viram_falhou(repo, db): assert liberar_lotes_orfaos(db) == 1 and repo.listar("r1")[0].status == "falhou"
```

- [ ] **Step 2: Run** `uv run pytest tests/repositories/test_shorts.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.** A migração segue o padrão das existentes (`migracao_insights`, `migracao_producao_canal`). `app.py` chama `liberar_lotes_orfaos` ao lado de `liberar_analises_orfas`.
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(shorts): persistência de lotes e propostas`

---

### Task 4: Serviço e rotas de propostas

**Files:**
- Create: `src/forge/services/shorts.py`, `src/forge/api/routes/shorts.py`
- Modify:
  - `src/forge/api/app.py` (registrar o router);
  - `src/forge/api/routes/__init__.py`, se for lá que os routers são reunidos.
- Test: `tests/services/test_shorts.py`, `tests/api/test_shorts.py`

**Interfaces:**
- Consumes: Tasks 1–3; `ControlPlaneService.enfileirar(conn, *, tema, tese, priority, config_snapshot, workflow_version, git_commit, canal_id)`
- Produces:
  - `sha_roteiro(run_dir: Path) -> str`: `sha256` de `video/roteiro.json`.
  - `elegivel(run: Run) -> bool`: `status == completed` e `formato_da_run(run.config_snapshot) == "longo"`.
  - `gerar_lote(repo: ShortsRepository, lote_id: str, run_dir: Path, settings, modelo=None) -> None`: corpo da BackgroundTask.
    - Toma `montar_broker(settings).exclusivo("llm")` quando `settings.provider == "lm-studio"` e nenhum modelo foi injetado. É o padrão de `executar_analise`.
    - Carrega `Roteiro` de `video/roteiro.json` e o `ResearchBundle` como `ScriptExecutor._load_bundle`. Extraia esse método para uma função pública reutilizável, `carregar_pesquisa(run_dir) -> ResearchBundle`, em `executors/roteiro.py`, e use-a nos dois lugares.
    - Chama `propor_shorts`.
    - `SemPropostaValida` vira `falhar_lote` com os descartes. Qualquer outra exceção vira `falhar_lote(erro="geracao_indisponivel")`, logada com o tipo do erro.
  - `snapshot_do_short(run_longo: Run, video_longo: Video, proposta: PropostaShort) -> dict`: devolve `{"preset": ..., "formato": "short", "origem_run_id": run_longo.id, "origem_tema": video_longo.tema, "proposta_short": proposta.model_dump(mode="json")}`, mais `"fluxo_geracao"` copiado do snapshot longo quando existe.
  - Rotas, no prefixo e no estilo de `runs.py` (mesma checagem de sessão e canal):
    - `GET /runs/{run_id}/shorts` → `{"elegivel": bool, "roteiro_sha256": str | None, "lotes": [LoteView + "desatualizado": bool]}`
    - `POST /runs/{run_id}/shorts/lotes` (202). Erros: 409 `run_inelegivel_shorts` e 409 `lote_em_andamento`. Agenda `gerar_lote` e devolve o mesmo corpo do GET.
    - `POST /runs/{run_id}/shorts/propostas/aprovar`, corpo `{"proposta_ids": [...]}` com 1 a 5 itens. Numa única `db.transaction(immediate=True)`, chama `ShortsRepository.aprovar` com um `criar_run` que usa `ControlPlaneService.enfileirar`:
      - `tema=proposta.ideia`, `tese=None`;
      - a prioridade da run longa;
      - `snapshot_do_short(...)`;
      - o mesmo `workflow_version` e `git_commit` que `create_video` usa;
      - `canal_id` do vídeo longo.
      
      Erros: 409 `lote_desatualizado` quando o lote da proposta tem `roteiro_sha256` diferente do atual, 422 para proposta inexistente ou de outra run. Devolve `{"aprovadas": {proposta_id: short_run_id}}`.
    - `POST /runs/{run_id}/shorts/propostas/descartar`, corpo `{"proposta_ids": [...]}`.

- [ ] **Step 1: Write the failing tests**

```python
# services
def test_gerar_lote_grava_propostas(fake_model, run_longo_no_disco, repo): ...
def test_gerar_lote_sem_validas_falha_com_descartes(...)
def test_gerar_lote_erro_de_modelo_vira_geracao_indisponivel(...)
def test_snapshot_do_short_herda_fluxo(run_longo_com_fluxo): assert snap["fluxo_geracao"]["id"] == "comentarios" and snap["formato"] == "short"
# api
def test_run_em_andamento_inelegivel(client): assert post(...).status_code == 409
def test_run_short_inelegivel(client): ...
def test_gerar_aprova_e_enfileira(client, fake_model):
    client.post(f"/runs/{rid}/shorts/lotes"); lote = client.get(f"/runs/{rid}/shorts").json()["lotes"][0]
    r = client.post(f"/runs/{rid}/shorts/propostas/aprovar", json={"proposta_ids": [lote["propostas"][0]["id"]]})
    short = get_run(r.json()["aprovadas"][...]); assert short.config_snapshot["origem_run_id"] == rid
def test_aprovar_duas_vezes_mesma_run(client, ...)  # Review Focus 5
def test_lote_desatualizado_recusa_aprovacao(client, ...)  # reescreve video/roteiro.json antes de aprovar
```

Use as rotas reais. Siga o arranjo de app, sessão e canal dos testes existentes em `tests/api/`.

- [ ] **Step 2: Run** os dois arquivos. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(shorts): gerar e aprovar propostas pela API`

---

### Task 5: Pesquisa do derivado copia a origem

**Files:**
- Modify:
  - `src/forge/domain/execucao.py`: `RunSnapshot.proposta_short` e `RunSnapshot.origem_run_dir`
  - `src/forge/executors/pesquisa.py`
- Test: `tests/executors/test_pesquisa.py`

**Interfaces:**
- Consumes: `PropostaShort` (Task 1); `carregar_pesquisa(run_dir)` (Task 4)
- Produces:
  - `RunSnapshot.proposta_short -> PropostaShort | None`
  - `RunSnapshot.origem_run_dir -> Path | None`: `output_root / origem_run_id` quando o snapshot tem `origem_run_id`.

Comportamento quando `context.proposta_short` não é `None`:
- Não chama o acervo nem o modelo.
- Não propõe recortes editoriais nem confere pauta.
- Lê a pesquisa da origem com `carregar_pesquisa(origem_run_dir)` e grava os mesmos artefatos que a pesquisa normal grava (`_write_artifacts`):
  - as passagens das `fontes` da proposta vêm primeiro, na ordem da proposta; depois as demais, na ordem original;
  - o `brief` ganha antes do texto original um bloco "## Proposta deste Short", com gancho, ideia, trecho base e fontes.
- Origem ausente ou ilegível falha com `FailureDetail`:
  - `code="origem_indisponivel"`, `failure_class=FailureClass.USER`, `retriable=False`;
  - `recommended_action`: "A run de origem não está mais no disco; gere o Short a partir de outra run".
- Fonte da proposta que não está na pesquisa da origem falha com `code="fonte_da_proposta_ausente"`, mesma classe.
- O gate de mínimo de fontes continua valendo.

- [ ] **Step 1: Write the failing tests**

```python
def test_derivado_nao_chama_acervo(acervo_que_explode, snapshot_derivado_com_origem): assert result.gate.approved
def test_derivado_poe_fontes_da_proposta_primeiro(...): assert [p.path for p in bundle.passages][:2] == proposta.fontes
def test_derivado_brief_tem_proposta(...): assert "## Proposta deste Short" in bundle.brief
def test_origem_ausente_falha_sem_retry(...): assert result.failure.code == "origem_indisponivel" and not result.failure.retriable
def test_fonte_ausente_na_origem_falha(...)
def test_short_do_zero_ainda_pesquisa(...)  # sem proposta_short: chama o acervo como antes
```

- [ ] **Step 2: Run** `uv run pytest tests/executors/test_pesquisa.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(shorts): pesquisa do Short derivado vem da run de origem`

---

### Task 6: Roteiro do derivado

**Files:**
- Modify:
  - `src/forge/orchestration/graph.py` (`montar_diretrizes` e `build_graph`)
  - `src/forge/executors/roteiro.py`
  - `src/forge/skills/canal_short.md`, `src/forge/skills/retention_short.md`
- Test: `tests/orchestration/` (o arquivo de grafo), `tests/executors/test_roteiro.py`, `tests/test_skills_canal.py`

**Interfaces:**
- Consumes: `RunSnapshot.proposta_short`, `config_snapshot["origem_tema"]`
- Produces:
  - `montar_diretrizes(...)`: mantém a assinatura atual, que desde o fechamento da Fase 1 já recebe `perfil`, e ganha os kwargs `proposta_short: PropostaShort | None = None` e `origem_tema: str | None = None`. As instruções do fluxo herdado já saem adaptadas ao Short por `instrucoes_do_fluxo`.
  - `build_graph(..., proposta_short=None, origem_tema=None)` repassa os dois para `montar_diretrizes`.

Texto que `proposta_short` acrescenta às diretrizes (fixe este texto, sem mudar nada):

```
Este Short nasce de uma proposta aprovada a partir do vídeo longo "{origem_tema}".
Gancho proposto: {gancho}
Ideia que o Short entrega sozinho: {ideia}
Trecho de origem ({secao}): {trecho}
Fontes prioritárias: {fontes separadas por vírgula}
Use o gancho proposto como primeira frase, ajustando só o necessário para o ritmo.
No Fecho, e somente nele, inclua uma frase calma convidando para o vídeo completo no canal. Em nenhuma outra seção mencione o vídeo longo.
```

Comportamento:
- `ScriptExecutor.execute` passa `proposta_short=context.proposta_short` e `origem_tema=context.config_snapshot.get("origem_tema")`.
- `validate` chama `conferir_roteiro(..., permite_referencia_longo_no_fecho=context.proposta_short is not None)`.
- Nas skills `canal_short.md` e `retention_short.md`, a regra de não citar outros vídeos ganha a exceção: "exceto a ponte para o vídeo completo no Fecho, quando as diretrizes pedirem".

- [ ] **Step 1: Write the failing tests**

```python
def test_diretrizes_com_proposta_short_tem_texto_fixo(): assert "No Fecho, e somente nele" in montar_diretrizes(proposta_short=p, origem_tema="X")
def test_diretrizes_sem_proposta_inalteradas(): assert montar_diretrizes(fluxo) == TEXTO_ATUAL
def test_executor_derivado_aceita_ponte_no_fecho(script_executor_fake, snapshot_derivado): assert result.gate.approved
def test_executor_do_zero_recusa_ponte_no_fecho(...): assert "referencia_longo" in codes
def test_skills_short_tem_excecao_do_fecho(): ...
```

- [ ] **Step 2: Run** os arquivos citados. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(shorts): roteiro do derivado segue a proposta e aponta o longo no Fecho`

---

### Task 7: Seção Shorts no painel

**Files:**
- Create: `web/components/shorts-run.tsx`, `web/components/shorts-run.test.tsx`
- Modify:
  - `web/components/run-outputs.tsx`, que monta a seção para runs longas concluídas;
  - o cliente de API do web, onde os outros `fetch` vivem;
  - os tipos do web;
  - `web/components/queue.tsx` e `web/components/history.tsx`, ou o componente compartilhado de linha onde a marca "Short" foi posta na Fase 1.
- Test: `web/components/shorts-run.test.tsx`

**Interfaces:**
- Consumes: as rotas da Task 4

Comportamento:
- A seção **Shorts** aparece na página da run quando `GET /runs/{id}/shorts` devolve `elegivel: true`.
- Botão **Gerar propostas**:
  - fica desabilitado enquanto há lote `gerando`, mostrando "Gerando propostas…";
  - o painel recarrega a cada 5 s enquanto houver lote `gerando`;
  - com lotes já existentes, o rótulo vira **Gerar outras propostas**.
- Cada lote mostra a data e, se for o caso, a marca "Desatualizado" e quantas propostas caíram e por quê (`descartes`).
- Cada proposta mostra gancho, ideia, trecho base (seção + trecho) e fontes. Proposta `proposta` em lote não desatualizado tem checkbox.
- **Produzir selecionados** chama `aprovar` e depois recarrega.
- **Descartar** fica por proposta.
- Proposta `aprovada` mostra o link para a run do Short (mesma navegação que a fila usa).
- Erro da API aparece no padrão de erro do painel, sem apagar a seção.
- Fila e histórico mostram, para derivados, "do vídeo: {origem_tema}" ao lado da marca Short.

- [ ] **Step 1: Write the failing tests**

```tsx
it("mostra a seção só para run elegível", ...)
it("gerar desabilita enquanto há lote gerando", ...)
it("produzir selecionados envia os ids marcados", ...)
it("lote desatualizado não tem checkbox", ...)
it("proposta aprovada mostra link da run", ...)
it("fila mostra origem do derivado", ...)
```

- [ ] **Step 2: Run** `cd web && npx vitest run shorts-run dashboard`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `cd web && npm test && npx tsc --noEmit`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(studio): seção Shorts na página da run`

---

### Task 8: Aceite do derivado

**Files:**
- Test: `tests/services/test_executors_acceptance.py`
- Modify: `CLAUDE.md` (completar a seção "Shorts")

Comportamento:
- Teste de aceite com fakes, no padrão do aceite do Short do zero da Fase 1:
  1. uma run longa concluída no disco;
  2. gerar o lote pela API com o modelo falso;
  3. aprovar uma proposta;
  4. a run de Short criada percorre as oito etapas e termina `completed`.
  
  Ao fim, confira:
  - o acervo falso nunca foi chamado na pesquisa;
  - `video/research.json` traz as fontes da proposta primeiro;
  - o Fecho cita o vídeo completo e o gate aprova;
  - `video.mp4` sai 1080×1920 pelo probe falso;
  - o snapshot traz `fluxo_geracao` igual ao do longo.
- `CLAUDE.md`, em poucas linhas:
  - o derivado é reconhecido por `proposta_short`;
  - a pesquisa copia a origem;
  - a ponte para o longo só no Fecho;
  - lote desatualizado não aprova;
  - a geração roda fora da fila.

- [ ] **Step 1: Write** `test_short_derivado_ponta_a_ponta`.
- [ ] **Step 2: Run** `uv run pytest tests/services/test_executors_acceptance.py -v`. Expected: PASS. Se falhar, o defeito está numa das Tasks 1–7: corrija lá.
- [ ] **Step 3: Update** `CLAUDE.md`.
- [ ] **Step 4: Run** `uv run pytest -q && cd web && npm test`. Expected: PASS.
- [ ] **Step 5: Commit** `test(shorts): aceite ponta a ponta do Short derivado`
