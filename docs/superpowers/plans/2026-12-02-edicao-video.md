# Edição do vídeo depois de gerado — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** O criador refaz imagens (mesmo prompt com semente nova, ou prompt editado), muda as palavras por vez da legenda queimada e a cauda final (longo e Short) de uma run, numa ação que grava a edição e refaz só as etapas necessárias.

**Architecture:** Ajustes por run no `config_snapshot` (`palavras_legenda`, `cauda_final_segundos`, `beats_editados`), lidos pelos executores antes da configuração. Um comando novo `editar` no `ControlPlaneService` valida, grava as chaves e invalida a partir de Imagens (se há beat) ou Montagem, reaproveitando o mesmo código do retry. Painel: ações na aba Imagens e bloco "Acabamento" na aba Vídeo.

**Tech Stack:** Python 3.13, pydantic, FastAPI, SQLite; Next.js/React + vitest.

**Spec:** `docs/superpowers/specs/2026-12-02-edicao-video-design.md`

## Global Constraints

- `palavras_legenda`: inteiro 1 a 8; ausente = `PALAVRAS_MAXIMO` (3).
- `cauda_final_segundos`: 0 a 20 (limites de `Settings.cauda_final_segundos`).
- `beats_editados`: `{beat_id: {"semente": int, "prompt": str | None}}`; `prompt` nulo = prompt do plano.
- Semente nova: sorteada (31 bits, `secrets.randbelow(2**31)`), diferente da semente atual do beat; ausência testada com `is None`, nunca falsidade.
- Edição aceita só com run `paused`/`failed`/`completed`, mutável, sem `aguardando_editorial`, com `video/midia.json` legível.
- Short: cauda padrão 0; longo: padrão da configuração (3 s).
- `.srt` enviado ao YouTube não muda; só a legenda queimada.
- Refazer Plano de mídia ou antes apaga só `beats_editados`.
- Nomes, logs e mensagens em português, `structlog` com key=value.
- Trabalhar num branch `feat/edicao-video` (worktree), nunca direto na `main` da pasta principal (prod roda dali).

## Review Focus

1. Beat editado duas vezes seguidas com "mesmo prompt": a segunda semente difere da primeira (não só da semente da run) — teste na Task 4.
2. Edição só de prompt num beat que já tinha semente editada: semente troca de novo — teste na Task 4.
3. Run com `config_snapshot["image_seed"]` diferente da configuração: `prepare` e `execute` usam a mesma semente, e o `input_hash` reflete a do snapshot — teste na Task 2.
4. Edição só de legenda numa run concluída e publicada: invalida Montagem e Validação, não Imagens nem Áudio — teste na Task 4.
5. Corpo de `/edicao` repetido com a mesma `Idempotency-Key`: devolve o mesmo comando e não sorteia semente nova — teste na Task 5.

---

### Task 1: Domínio da edição e legenda com máximo configurável

**Files:**
- Create: `src/forge/domain/edicao.py`
- Modify: `src/forge/services/legenda_short.py` (`gerar_deixas_short`)
- Test: `tests/domain/test_edicao.py`, `tests/services/test_legenda_short.py`

**Interfaces:**
- Produces:
  - `PALAVRAS_LEGENDA_MIN = 1`, `PALAVRAS_LEGENDA_MAX = 8`, `CHAVE_BEATS = "beats_editados"`, `CHAVE_PALAVRAS = "palavras_legenda"`, `CHAVE_CAUDA = "cauda_final_segundos"`.
  - `class BeatEditado(BaseModel)`: `id: str` (1–64), `prompt: str | None = None` (aparado; vazio após aparar → erro de validação). `extra="forbid"`.
  - `class EdicaoRun(BaseModel)`: `palavras_legenda: int | None = Field(None, ge=1, le=8)`, `cauda_final_segundos: float | None = Field(None, ge=0, le=20)`, `beats: list[BeatEditado] = []` (ids distintos, até 200). `extra="forbid"`. Propriedade `vazia -> bool`.
  - `def beat_efetivo(beat: Beat, snapshot: Mapping[str, Any], semente_run: int) -> tuple[str, int]` — prompt e semente do beat considerando `beats_editados`.
  - `def palavras_legenda(snapshot: Mapping[str, Any], padrao: int) -> int`.
  - `def sortear_semente(atual: int, sortear: Callable[[], int]) -> int` — repete o sorteio até diferir de `atual`.
  - `gerar_deixas_short(blocos, tempos, *, ocultar=None, maximo: int = PALAVRAS_MAXIMO)`.

- [ ] **Step 1: Write the failing tests**

```python
def test_beat_efetivo_sem_edicao_usa_plano_e_semente_da_run():
    beat = Beat(id="b01", bloco_id="x", prompt="nebulosa")
    assert beat_efetivo(beat, {}, 42) == ("nebulosa", 42)

def test_beat_efetivo_com_prompt_nulo_mantem_prompt_do_plano():
    snap = {"beats_editados": {"b01": {"semente": 7, "prompt": None}}}
    assert beat_efetivo(Beat(id="b01", bloco_id="x", prompt="nebulosa"), snap, 42) == ("nebulosa", 7)

def test_beat_efetivo_semente_zero_vale():
    snap = {"beats_editados": {"b01": {"semente": 0, "prompt": "outro"}}}
    assert beat_efetivo(Beat(id="b01", bloco_id="x", prompt="nebulosa"), snap, 42) == ("outro", 0)

def test_sortear_semente_nunca_repete_a_atual():
    valores = iter([5, 5, 9])
    assert sortear_semente(5, lambda: next(valores)) == 9

def test_edicao_rejeita_prompt_em_branco_e_ids_repetidos():
    with pytest.raises(ValidationError):
        EdicaoRun(beats=[BeatEditado(id="b01", prompt="   ")])
    with pytest.raises(ValidationError):
        EdicaoRun(beats=[BeatEditado(id="b01"), BeatEditado(id="b01")])

def test_edicao_limites():
    with pytest.raises(ValidationError): EdicaoRun(palavras_legenda=9)
    with pytest.raises(ValidationError): EdicaoRun(cauda_final_segundos=20.5)
    assert EdicaoRun().vazia and not EdicaoRun(palavras_legenda=1).vazia

def test_palavras_legenda_padrao():
    assert palavras_legenda({}, 3) == 3 and palavras_legenda({"palavras_legenda": 1}, 3) == 1
```

Em `tests/services/test_legenda_short.py`:

```python
def test_gerar_deixas_short_respeita_maximo():
    # bloco com 6 palavras; maximo=1 → 6 deixas de 1 palavra; maximo=6 → 1 deixa
    ...
    assert [len(d.texto.split()) for d in gerar_deixas_short(blocos, tempos, maximo=1)] == [1] * 6
    assert len(gerar_deixas_short(blocos, tempos, maximo=6)) == 1
```

- [ ] **Step 2: Run** `uv run pytest tests/domain/test_edicao.py tests/services/test_legenda_short.py -v` — Expected: FAIL (módulo/parâmetro inexistente).
- [ ] **Step 3: Implement** `domain/edicao.py` e o parâmetro `maximo` em `gerar_deixas_short`, repassado a `agrupar_palavras`.
- [ ] **Step 4: Run** o mesmo comando — Expected: PASS.
- [ ] **Step 5: Commit** `feat(edicao): dominio da edicao por run e legenda com maximo de palavras`

---

### Task 2: Imagens usam prompt e semente efetivos por beat

**Files:**
- Modify: `src/forge/executors/imagens.py` (`prepare` ~89-116, `execute` ~141-265)
- Test: `tests/executors/test_imagens.py`

**Interfaces:**
- Consumes: `beat_efetivo` (Task 1).
- Produces: `ImagensExecutor._semente_run(context) -> int` (snapshot `image_seed` ou `settings.image_seed`, com `is None`); item do plano com `input={"beat": ..., "prompt": <efetivo>, "seed": <efetiva>}`; metadado do artefato `prompt`/`seed` efetivos.

- [ ] **Step 1: Write the failing tests**

```python
def test_prepare_usa_semente_do_snapshot(...):
    # snapshot image_seed=99 ≠ settings.image_seed=42
    # input_hash do beat == sha256(beat.id + cliente.cache_key(prompt, 99, preset, []))

def test_beat_editado_muda_so_o_proprio_hash(...):
    # sem edição vs beats_editados={"b02": {"semente": 7, "prompt": None}}
    # hash de b02 muda; hashes de b01 e b03 iguais

def test_execute_gera_beat_editado_com_prompt_e_semente_novos(...):
    # cliente falso registra chamadas generate(prompt, seed)
    # beats_editados={"b02": {"semente": 7, "prompt": "outro prompt"}}
    # chamada de b02 == ("outro prompt", 7); metadado do artefato b02 tem prompt "outro prompt", seed 7
```

- [ ] **Step 2: Run** `uv run pytest tests/executors/test_imagens.py -v` — Expected: os três novos FAIL.
- [ ] **Step 3: Implement** — `prepare` e `execute` calculam `(prompt, seed) = beat_efetivo(beat, context.config_snapshot, self._semente_run(context))`; `execute` lê do `item.input` em vez de recalcular. A thumbnail continua com a semente da run.
- [ ] **Step 4: Run** `uv run pytest tests/executors -v` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(imagens): prompt e semente por beat a partir da edicao da run`

---

### Task 3: Montagem lê palavras da legenda e cauda do Short

**Files:**
- Modify: `src/forge/domain/formato.py` (`PerfilFormato`, `PERFIL_SHORT`), `src/forge/executors/montagem.py` (`_cauda` ~179, `_acabamento_hash` ~203, `_legenda_queimada` ~515), `src/forge/infrastructure/config.py:95` (comentário)
- Test: `tests/executors/test_montagem.py`, `tests/domain/test_formato.py`

**Interfaces:**
- Consumes: `palavras_legenda`, `CHAVE_PALAVRAS` (Task 1).
- Produces: `PerfilFormato.cauda_padrao_segundos: float | None` (longo `None` = usa `Settings`; Short `0.0`); `PERFIL_SHORT.cauda_final = True`.

- [ ] **Step 1: Write the failing tests**

```python
def test_short_sem_edicao_tem_cauda_zero(...):     # _cauda(contexto short) == 0.0 mesmo com settings 3.0
def test_short_com_cauda_na_run(...):              # snapshot cauda_final_segundos=2 → _cauda == 2.0; final.mp4 metadata cauda_segundos == 2
def test_longo_sem_edicao_usa_settings(...):       # settings 3.0 → 3.0
def test_palavras_legenda_muda_hash_da_montagem(...):  # prepare().input_hash difere entre snapshot {} e {"palavras_legenda": 1}
def test_legenda_queimada_usa_palavras_da_run(...):    # .ass com palavras_legenda=1 tem só eventos de 1 palavra
```

- [ ] **Step 2: Run** `uv run pytest tests/executors/test_montagem.py tests/domain/test_formato.py -v` — Expected: novos FAIL.
- [ ] **Step 3: Implement** — `_cauda`: snapshot → `perfil.cauda_padrao_segundos` (se não `None`) → settings; `_acabamento_hash` ganha `f"palavras={...}"`; `_legenda_queimada` passa `maximo=palavras_legenda(context.config_snapshot, PALAVRAS_MAXIMO)`.
- [ ] **Step 4: Run** `uv run pytest tests/executors tests/domain -v` e `uv run pytest tests/services/test_executors_acceptance.py -k short -v` — Expected: PASS (o Short ponta a ponta segue sem cauda).
- [ ] **Step 5: Commit** `feat(montagem): palavras da legenda por run e cauda opcional no Short`

---

### Task 4: Comando `editar` no control plane

**Files:**
- Modify: `src/forge/domain/operacao.py` (`CommandType.EDITAR = "editar"`), `src/forge/services/control_plane.py` (`request_retry_stage` 335-420)
- Test: `tests/services/test_control_plane.py`

**Interfaces:**
- Consumes: `EdicaoRun`, `sortear_semente`, chaves (Task 1).
- Produces:
  - `class EdicaoInvalida(ValueError)` com atributo `codigo: str` (`edicao_vazia`, `beat_desconhecido`), em `control_plane.py`.
  - `ControlPlaneService.editar_run(run_id: str, edicao: EdicaoRun, *, beats_validos: frozenset[str], semente_padrao: int, idempotency_key: str, sortear: Callable[[], int] = lambda: secrets.randbelow(2**31)) -> Command`.
  - Helper privado `_reiniciar_a_partir_de(conn, operacao, run, stage, snapshot, *, command_id) -> None`, extraído do corpo de `request_retry_stage` (checagens de status e travas editoriais, limpeza de chaves, invalidação, irmãs, save, eventos). `request_retry_stage` passa a chamá-lo; quando o fecho contém `PLANO_MIDIA`, remove também `CHAVE_BEATS`.

- [ ] **Step 1: Write the failing tests**

```python
def test_editar_so_legenda_invalida_montagem_e_validacao(...):
    # run completed; editar_run(EdicaoRun(palavras_legenda=2))
    # snapshot["palavras_legenda"] == 2; etapas pending: montagem, validacao; imagens/audio seguem succeeded; run queued
    # evento "run.editada" com payload {"palavras_legenda": 2, "beats": []}

def test_editar_beat_invalida_a_partir_de_imagens_e_sorteia_semente(...):
    # sortear=iter([42, 77]).__next__, semente_padrao=42 → beats_editados["b02"] == {"semente": 77, "prompt": None}

def test_editar_beat_duas_vezes_troca_a_semente_editada(...):
    # já com {"b02": {"semente": 77, ...}}, sortear devolve 77 depois 5 → semente 5

def test_editar_prompt_troca_semente_tambem(...):

def test_editar_recusa_beat_desconhecido_e_edicao_vazia(...):
    # EdicaoInvalida codigo "beat_desconhecido" / "edicao_vazia"; snapshot intacto

def test_editar_recusa_run_rodando_e_aguardando_editorial(...):
    # TransicaoInvalida

def test_editar_idempotente_nao_sorteia_de_novo(...):
    # mesma key duas vezes → mesmo command.id; sortear chamado só na primeira

def test_retry_de_plano_midia_limpa_beats_editados_e_mantem_legenda_e_cauda(...):

def test_retry_de_montagem_mantem_as_tres_edicoes(...):
```

- [ ] **Step 2: Run** `uv run pytest tests/services/test_control_plane.py -v` — Expected: novos FAIL.
- [ ] **Step 3: Implement** — refatorar primeiro (`_reiniciar_a_partir_de`), rodar a suíte do control plane, depois `editar_run`: `edicao.vazia` → `EdicaoInvalida("edicao_vazia")`; ids fora de `beats_validos` → `beat_desconhecido`; idempotência com `CommandType.EDITAR` e `stage` = etapa de partida; para cada beat, `atual = beats_editados[id]["semente"]` se presente, senão `snapshot.get("image_seed")` se não `None`, senão `semente_padrao`; etapa de partida `IMAGENS` se há beat, senão `MONTAGEM`; evento `run.editada` com o que mudou (sem sementes no texto da mensagem).
- [ ] **Step 4: Run** `uv run pytest tests/services -v` — Expected: PASS (incluindo `test_control_plane_acceptance.py` e `test_worker_acceptance.py`).
- [ ] **Step 5: Commit** `feat(control-plane): comando editar grava a edicao e refaz so o necessario`

---

### Task 5: Rota `POST /api/runs/{run_id}/edicao`

**Files:**
- Modify: `src/forge/api/routes/runs.py` (depois de `retry_stage`)
- Test: `tests/api/test_runs.py`

**Interfaces:**
- Consumes: `ControlPlaneService.editar_run`, `EdicaoInvalida` (Task 4), `EdicaoRun` (Task 1).
- Produces: `POST /api/runs/{run_id}/edicao`, header `Idempotency-Key` obrigatório, corpo `EdicaoRun`, resposta `CommandResponse`. Erros: 404 run; 409 `sem_plano_midia` (midia.json ausente/ilegível), 409 transição/travas, 409 somente leitura; 422 `edicao_vazia`, `beat_desconhecido`, validação pydantic.

- [ ] **Step 1: Write the failing tests**

```python
def test_edicao_sem_midia_json_responde_409_sem_plano_midia(...):
def test_edicao_com_beat_desconhecido_responde_422(...):
def test_edicao_legenda_responde_comando_e_enfileira(...):   # 200, run queued, snapshot palavras_legenda
def test_edicao_sem_idempotency_key_responde_422(...):
def test_edicao_repetida_mesma_chave_devolve_mesmo_comando(...):
```

- [ ] **Step 2: Run** `uv run pytest tests/api/test_runs.py -k edicao -v` — Expected: FAIL (404 de rota).
- [ ] **Step 3: Implement** — `run_dir = Path(settings.studio_runs_dir) / run_id`; `carregar_modelo(run_dir / "video" / "midia.json", PlanoMidia)`; falha → 409 `sem_plano_midia`; `beats_validos = frozenset(b.id for b in plano.beats)`; `semente_padrao = settings.image_seed`; mapear exceções como em `retry_stage`.
- [ ] **Step 4: Run** `uv run pytest tests/api -v` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(api): rota de edicao da run`

---

### Task 6: Cliente web e comando no painel

**Files:**
- Modify: `web/lib/contracts.ts` (`CommandType` += `"editar"`, tipo `EdicaoRun`), `web/lib/api.ts` (`StudioApi.editarRun`), `web/hooks/use-dashboard.ts(x)` (`editar`), `web/components/dashboard.tsx:502` (passar `onEditar` a `RunOutputs`)
- Test: `web/lib/api.contract.test.ts`, `web/hooks/use-dashboard.test.tsx`

**Interfaces:**
- Produces:
  - `type EdicaoRun = { palavras_legenda?: number; cauda_final_segundos?: number; beats?: { id: string; prompt?: string | null }[] }`.
  - `editarRun(id: string, edicao: EdicaoRun, key: string): Promise<CommandResponse>` — POST JSON com `Idempotency-Key`.
  - Hook: `editar: (edicao: EdicaoRun) => Promise<void>` via `runCommand`.
  - `RunOutputs` prop `onEditar?: (edicao: EdicaoRun) => Promise<void>`.

- [ ] **Step 1: Write the failing tests** — contrato: `"POST /api/runs/{run_id}/edicao"` na lista de rotas e chamada envia corpo JSON e a chave; hook: `editar` chama `api.editarRun` com a run em foco.
- [ ] **Step 2: Run** `cd web && npx vitest run lib/api.contract.test.ts hooks/use-dashboard.test.tsx` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** o mesmo — Expected: PASS.
- [ ] **Step 5: Commit** `feat(web): cliente e comando de edicao da run`

---

### Task 7: Painel — refazer imagens e acabamento

**Files:**
- Modify: `web/components/run-outputs.tsx` (`ImageOutputs` ~274, `VideoOutputs` ~302, `RunOutputs` ~312), CSS do componente onde os estilos de `.output-detail` já vivem
- Test: `web/components/run-outputs.test.tsx`

**Interfaces:**
- Consumes: `onEditar`, `EdicaoRun` (Task 6).

Comportamento:
- Aba Imagens, imagem selecionada: botões "Refazer" e "Editar prompt". "Editar prompt" abre `textarea` com o prompt efetivo (metadado `prompt` do artefato). Cada escolha entra numa lista pendente; barra fixa "N imagens para refazer · Aplicar · Descartar". Aplicar envia `beats` e limpa a lista.
- Aba Vídeo: bloco "Acabamento" com "Palavras por vez na legenda" (1–8, valor atual do snapshot ou 3) e "Segundos depois da última palavra" (0–20, passo 0,5; valor atual do snapshot, ou 0 no Short, ou "padrão" no longo). Botão "Aplicar e remontar" envia só o que mudou.
- Controles desabilitados fora de `paused`/`failed`/`completed`, com o texto "Pause a run para editar".
- Run com publicação concluída: aviso "O vídeo no YouTube não muda; este novo arquivo fica só no Studio." (usar `publicacaoDaRun` de `web/lib/publicacao-run.ts`).
- Erro da API aparece no próprio bloco (mensagem com o código).

- [ ] **Step 1: Write the failing tests**

```tsx
it("refazer duas imagens envia um pedido com os dois beats", ...)       // beats: [{id:"b01",prompt:null},{id:"b03",prompt:null}]
it("editar prompt envia o texto novo", ...)                              // beats: [{id:"b02",prompt:"novo"}]
it("acabamento envia só o campo alterado", ...)                          // { palavras_legenda: 2 }
it("controles desabilitados com a run rodando", ...)
it("run publicada mostra o aviso do YouTube", ...)
```

- [ ] **Step 2: Run** `cd web && npx vitest run components/run-outputs.test.tsx` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `cd web && npx vitest run && npx tsc --noEmit && npx eslint components/run-outputs.tsx` — Expected: PASS, sem erros.
- [ ] **Step 5: Commit** `feat(web): refazer imagens e ajustar acabamento na pagina da run`

---

### Task 8: Documentação e verificação final

**Files:**
- Modify: `CLAUDE.md` (subseção "Edição do vídeo" em "Acabamento do vídeo"), `README.md` só se citar cauda/legenda

- [ ] **Step 1:** Escrever a subseção: chaves do snapshot, comando `/edicao`, regra de invalidação, semente sorteada, Short com cauda padrão 0, `.srt` intacto, limpeza de `beats_editados` no retry do plano.
- [ ] **Step 2: Run** `uv run pytest` — Expected: tudo passa.
- [ ] **Step 3: Run** `cd web && npx vitest run && npx tsc --noEmit` — Expected: tudo passa.
- [ ] **Step 4:** Verificação no painel (dev server do branch, não o prod): numa run concluída de teste, mudar palavras para 1, aplicar, conferir que só Montagem/Validação reiniciam e o `legenda-queimada.ass` novo tem uma palavra por evento; refazer uma imagem e conferir que só ela foi gerada (sha256 das outras imagens em `video/images/` igual ao de antes; o `item.started` sai para todo beat, inclusive os que voltam do cache, então não serve de prova).
- [ ] **Step 5: Commit** `docs: edicao do video no CLAUDE.md`
