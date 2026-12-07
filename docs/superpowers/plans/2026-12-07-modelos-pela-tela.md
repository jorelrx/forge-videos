# Modelos pela tela — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** O criador escolhe pelo painel o provider/modelo da Produção e o da Mente; a troca vale na próxima etapa ou sessão, sem editar `.env` nem reiniciar.

**Architecture:** Tabela `configuracao_modelos` (migração v21) com uma linha por escopo; sem linha vale o `.env`. Uma função pura aplica as linhas sobre `Settings`; a API usa um serviço `ModelosEfetivos` a cada uso; o worker põe o modelo da Produção no `RunSnapshot` e o filho o aplica no próprio ambiente; a sessão da Mente grava provider, modelo e preço no preparo e a execução usa só isso. O revisor separado é removido.

**Tech Stack:** Python 3.13, FastAPI, SQLite (`Database`), pydantic-settings, pytest; Next.js/React, vitest.

**Spec:** [docs/superpowers/specs/2026-12-07-modelos-pela-tela-design.md](../specs/2026-12-07-modelos-pela-tela-design.md)

## Global Constraints

- Providers da Produção: `anthropic`, `openai`, `lm-studio`, `codex`, `claude`. Da Mente: `claude`, `anthropic`, `openai`.
- `modelo` até 200 caracteres, sem só espaços; nulo = padrão do provider (`MODELO_PADRAO`, e `claude-sonnet-5-5` na Mente para `claude`/`anthropic`).
- Preços só no escopo `mente`, os dois juntos ou nenhum, `> 0`.
- Chave de API nunca vai ao banco, à resposta da API nem à tela (só `chave_presente: bool`).
- Provider escolhido na tela nunca herda `FORGE_MODEL` do `.env`; se o provider da linha difere do provider do `.env`, a `FORGE_API_KEY` genérica não é herdada.
- Sem linha = `.env`; na API o `.env` é relido a cada uso (só os campos de modelo).
- Etapa em andamento e sessão da Mente já preparada nunca trocam de modelo.
- Logs com `structlog`, chave=valor, nomes em português (`configuracao_modelo_alterada`, `configuracao_modelos_ilegivel`).
- CLI (`forge roteiro`, `forge temas`) continua só com `.env` e `--provider`.

## Review Focus

1. Tela escolhe `claude` sem modelo enquanto o `.env` tem `FORGE_MODEL=gpt-6.1-sol`: o filho e a API usam `claude-opus-5-5`, nunca `gpt-6.1-sol` (Tasks 2 e 4).
2. `.env` com `FORGE_PROVIDER=openai` e `FORGE_API_KEY=...`, tela escolhe `anthropic`: a chave genérica não vai para a Anthropic; sem `FORGE_ANTHROPIC_API_KEY` o PUT recusa `chave_ausente` (Tasks 2 e 6).
3. Tabela mudada entre o preparo de um ciclo da Mente e a execução: chamada e custo seguem o modelo gravado na sessão (Task 5).
4. Conversa reaberta depois de trocar o modelo da Mente para um sem preço: continua funcionando com o modelo dela, sem `ValueError` (Task 5).
5. Banco travado ao ler a configuração: etapa e sessão seguem com o `.env` e loga `configuracao_modelos_ilegivel` (Tasks 3 e 4).

---

### Task 1: Remover o revisor separado

**Files:**
- Modify: `src/forge/infrastructure/config.py` (campos `review_provider`, `review_model`, validador `revisor_nao_pode_ser_local`)
- Modify: `src/forge/llms/model.py:146-156` (apagar `build_review_model`)
- Modify: `src/forge/orchestration/graph.py:177-191,299-300` (tirar `revisor=`; `revisor_provider=settings.provider`, `revisor_model=getattr(model, "model", None)`)
- Modify: `src/forge/executors/roteiro.py:142-148,238` (tirar a chave `revisor` do `input_hash` e o `revisor=`)
- Modify: `src/forge/cli.py:14,339-340`, `src/forge/services/saude.py:81-84`, `src/forge/services/preflight.py:239,265`, `src/forge/api/routes/system.py:50-51`
- Test: os testes existentes que citam `review_provider`, `build_review_model` ou `revisor=` (achar com `rg "review_provider|review_model|build_review_model|revisor=" tests`)

**Interfaces:**
- Produces: `build_graph(model, settings, inicio="tema", *, ...)` sem `revisor`; `Settings` sem `review_*`.

- [ ] **Step 1: Ajustar testes.** Apagar os testes que só exercitam o revisor separado; nos que passam `revisor=`, tirar o argumento. Acrescentar em `tests/services/test_saude.py` (ou onde `usos_dos_servicos` é testado):

```python
def test_revisao_usa_o_servico_do_escritor():
    usos = usos_dos_servicos(Settings(_env_file=None, provider="codex"))
    assert "revisão" in usos["codex"] and "roteiro" in usos["codex"]

def test_review_provider_no_env_e_ignorado(monkeypatch):
    monkeypatch.setenv("FORGE_REVIEW_PROVIDER", "claude")
    assert not hasattr(Settings(_env_file=None), "review_provider")
```

- [ ] **Step 2:** `uv run pytest -k "saude or graph or roteiro or system or cli" -q` — FAIL nos novos.
- [ ] **Step 3:** Remover os campos e usos listados. `extra="ignore"` cuida de `FORGE_REVIEW_*` antigos.
- [ ] **Step 4:** `uv run pytest -q` — PASS; `rg "review_provider|review_model|build_review_model" src` sem resultado.
- [ ] **Step 5: Commit** `refactor: revisor usa o modelo do escritor`

---

### Task 2: Tipos, migração v21, repositório e aplicação pura

**Files:**
- Create: `src/forge/domain/configuracao_modelos.py`
- Create: `src/forge/repositories/configuracao_modelos.py`
- Modify: `src/forge/repositories/migrations.py` (`LATEST_SCHEMA_VERSION = 21`, `_upgrade_v20_to_v21`, `MIGRATIONS[20]`)
- Test: `tests/domain/test_configuracao_modelos.py`, `tests/repositories/test_configuracao_modelos.py`, `tests/repositories/test_migrations.py`

**Interfaces:**
- Produces (domain):
  - `EscopoModelo = Literal["producao", "mente"]`; `PROVIDERS_PRODUCAO`, `PROVIDERS_MENTE` (tuplas, valores das Global Constraints); `MODELO_MAX = 200`; `MODELO_PADRAO_MENTE = "claude-sonnet-5-5"`.
  - `@dataclass(frozen=True) class LinhaModelo: escopo: EscopoModelo; provider: str; modelo: str | None; preco_entrada_usd_mtok: float | None; preco_saida_usd_mtok: float | None; atualizado_por: str; atualizado_em: str`
  - `class ModeloProducao(BaseModel)` (`extra="forbid"`, `frozen=True`): `provider: Literal["anthropic","lm-studio","openai","codex","claude"]`, `modelo: str`.
  - `modelo_producao_de(linha: LinhaModelo) -> ModeloProducao` — `modelo` ou `MODELO_PADRAO[provider]`.
  - `aplicar_modelos(settings: Settings, linhas: Mapping[str, LinhaModelo]) -> Settings` — `settings.model_copy(update=...)`. Produção: `provider`, `model` (sempre resolvido), e `api_key=None` quando o provider da linha difere de `settings.provider`. Mente: `mente_canal_provider`, `mente_canal_model` (linha ou nulo), e os dois preços da linha quando presentes (senão mantém os do `settings`).
  - `aplicar_sessao_mente(settings: Settings, provider: str | None, modelo: str | None, preco: tuple[float, float] | None) -> Settings` — `provider` nulo devolve `settings` intacto (sessão antiga); senão grava `mente_canal_provider`, `mente_canal_model`, e os preços (`None` limpa os dois).
- Produces (repositório): `ConfiguracaoModelosRepository(db: Database)` com `ler() -> dict[str, LinhaModelo]`, `gravar(linha: LinhaModelo) -> None` (UPSERT por `escopo`), `apagar(escopo: EscopoModelo) -> bool`.
- Migração v21: tabela `configuracao_modelos` (colunas do spec, `escopo` PK com `CHECK (escopo IN ('producao','mente'))`, preços com `CHECK` de "os dois ou nenhum") e, em `mente_canal_sessoes`, `ALTER TABLE ... ADD COLUMN provider TEXT`, `preco_entrada_usd_mtok REAL`, `preco_saida_usd_mtok REAL`.

- [ ] **Step 1: Testes que falham**

```python
def test_producao_com_modelo_nulo_nao_herda_forge_model():
    base = Settings(_env_file=None, provider="codex", model="gpt-6.1-sol")
    s = aplicar_modelos(base, {"producao": _linha("producao", "claude", None)})
    assert (s.provider, s.resolved_model) == ("claude", "claude-opus-5-5")

def test_chave_generica_nao_atravessa_provider():
    base = Settings(_env_file=None, provider="openai", api_key="sk-x")
    s = aplicar_modelos(base, {"producao": _linha("producao", "anthropic", "claude-opus-4-8")})
    assert s.api_key is None

def test_mesmo_provider_mantem_chave_generica():
    base = Settings(_env_file=None, provider="openai", api_key="sk-x")
    assert aplicar_modelos(base, {"producao": _linha("producao", "openai", "gpt-5-nano")}).api_key == "sk-x"

def test_mente_com_preco():
    s = aplicar_modelos(Settings(_env_file=None),
                        {"mente": _linha("mente", "openai", "gpt-x", 1.0, 4.0)})
    assert (s.mente_canal_provider, s.resolved_mente_canal_model, s.mente_canal_preco_usd_mtok) == ("openai", "gpt-x", (1.0, 4.0))

def test_sem_linhas_devolve_igual():
    base = Settings(_env_file=None, provider="codex")
    assert aplicar_modelos(base, {}) == base

def test_sessao_antiga_sem_provider_fica_igual():
    base = Settings(_env_file=None)
    assert aplicar_sessao_mente(base, None, "claude-opus-5-5", None) is base

def test_repositorio_upsert_e_apagar(db):  # tests/repositories
    repo = ConfiguracaoModelosRepository(db)
    repo.gravar(_linha("producao", "codex", None)); repo.gravar(_linha("producao", "claude", "claude-opus-5-5"))
    assert repo.ler()["producao"].provider == "claude"
    assert repo.apagar("producao") is True and repo.ler() == {}

def test_v21_cria_tabela_e_colunas_da_sessao(v1_db):  # test_migrations.py
    migrate(v1_db)
    # PRAGMA table_info: configuracao_modelos existe; mente_canal_sessoes tem provider, preco_entrada_usd_mtok, preco_saida_usd_mtok
```

- [ ] **Step 2:** `uv run pytest tests/domain/test_configuracao_modelos.py tests/repositories/test_configuracao_modelos.py tests/repositories/test_migrations.py -q` — FAIL (import).
- [ ] **Step 3:** Implementar domain, repositório e migração conforme Interfaces.
- [ ] **Step 4:** Mesmo comando — PASS; `uv run pytest tests/repositories -q` — PASS.
- [ ] **Step 5: Commit** `feat: configuracao de modelos no banco (v21)`

---

### Task 3: Serviço `ModelosEfetivos` e leitores da API

**Files:**
- Create: `src/forge/services/configuracao_modelos.py`
- Modify: `src/forge/api/app.py` (`ApiServices.modelos`, `build_api_services`, `create_app`; saúde)
- Modify: `src/forge/services/saude.py` (`StudioHealthService(..., usos: Callable[[], dict[str, tuple[str, ...]]] | None = None)`; quando dado, vence `probes.usos`)
- Modify: `src/forge/api/routes/system.py` (`/config/effective` lê `services.modelos.settings()`)
- Modify: `src/forge/api/routes/board.py:57`, `src/forge/api/routes/shorts.py:87`, `src/forge/api/routes/mente_canal.py:76-77` (`_settings` devolve `services.modelos.settings()`)
- Modify: `src/forge/api/__main__.py` (agendador recebe o serviço) e `src/forge/services/agenda_mente_canal.py:_disparar` (usa `self.modelos.settings()` quando há serviço)
- Test: `tests/services/test_configuracao_modelos.py`, `tests/api/test_system.py`

**Interfaces:**
- Consumes: Task 2 (`ConfiguracaoModelosRepository`, `aplicar_modelos`).
- Produces: `class ModelosEfetivos: __init__(self, db: Database, base: Settings, *, reler_env: Callable[[], Settings] | None = None)`; `settings(self) -> Settings`; `producao(self) -> ModeloProducao | None` (só com linha `producao`). `reler_env` dado: os campos `provider`, `model`, `api_key`, `mente_canal_provider`, `mente_canal_model` e os dois preços da Mente vêm de `reler_env()` antes de aplicar as linhas. `sqlite3.Error` ao ler → log `configuracao_modelos_ilegivel` e aplica nenhuma linha.
- `ApiServices.modelos: ModelosEfetivos` (padrão montado em `build_api_services` com `reler_env=Settings` só quando `settings` veio de `get_settings()`, isto é, `settings is None`; testes passam `settings` e ficam sem releitura).

- [ ] **Step 1: Testes que falham**

```python
def test_linha_vence_o_env(db):
    ConfiguracaoModelosRepository(db).gravar(_linha("producao", "claude", None))
    assert ModelosEfetivos(db, Settings(_env_file=None, provider="codex")).settings().provider == "claude"

def test_sem_linha_reler_env_pega_edicao(db):
    atual = {"provider": "codex"}
    m = ModelosEfetivos(db, Settings(_env_file=None), reler_env=lambda: Settings(_env_file=None, **atual))
    assert m.settings().provider == "codex"
    atual["provider"] = "claude"
    assert m.settings().provider == "claude"

def test_banco_ilegivel_cai_no_env(db, monkeypatch):
    monkeypatch.setattr(ConfiguracaoModelosRepository, "ler", _levanta(sqlite3.OperationalError("locked")))
    assert ModelosEfetivos(db, Settings(_env_file=None, provider="codex")).settings().provider == "codex"

def test_config_efetiva_segue_a_tabela(client, services):  # tests/api/test_system.py
    ConfiguracaoModelosRepository(services.commands.db).gravar(_linha("producao", "claude", None))
    gen = client.get("/api/system/config/effective").json()["generation"]
    assert (gen["llm_provider"], gen["llm_model"]) == ("claude", "claude-opus-5-5")
    assert "review_provider" not in gen

def test_saude_marca_servico_do_provider_da_tabela(client, services):
    ConfiguracaoModelosRepository(services.commands.db).gravar(_linha("producao", "claude", None))
    # GET da rota de serviços: "claude" com enabled True e uso "roteiro"
```

- [ ] **Step 2:** `uv run pytest tests/services/test_configuracao_modelos.py tests/api/test_system.py -q` — FAIL.
- [ ] **Step 3:** Implementar o serviço e trocar os leitores listados. Saúde: `create_app` passa `usos=lambda: usos_dos_servicos(services.modelos.settings())`.
- [ ] **Step 4:** `uv run pytest tests/api tests/services -q` — PASS.
- [ ] **Step 5: Commit** `feat: api le o modelo efetivo a cada uso`

---

### Task 4: Modelo da Produção do worker ao processo filho

**Files:**
- Modify: `src/forge/domain/execucao.py:129-141` (`RunSnapshot.modelo_producao: ModeloProducao | None = None`)
- Modify: `src/forge/executors/process.py:77-118` (`_snapshot` lê `ConfiguracaoModelosRepository(context.db)` quando `context.db` não é `None`)
- Modify: `src/forge/executors/entrypoint.py:63-72` (`aplicar_modelo_no_ambiente(snapshot.modelo_producao)` antes de `_implementation(stage)` e do `Settings()`)
- Test: `tests/executors/test_process.py`, `tests/executors/test_entrypoint.py` (os arquivos existentes desses módulos)

**Interfaces:**
- Consumes: Task 2 (`ModeloProducao`, `modelo_producao_de`, repositório).
- Produces: `aplicar_modelo_no_ambiente(modelo: ModeloProducao | None, environ: MutableMapping[str, str] = os.environ) -> None` em `entrypoint.py`: com modelo, grava `FORGE_PROVIDER` e `FORGE_MODEL` (sempre o modelo resolvido) e, se o provider difere do `Settings()` lido antes, remove `FORGE_API_KEY` do `environ`; `None` não mexe em nada. `sqlite3.Error` no `_snapshot` → log `configuracao_modelos_ilegivel` e `modelo_producao=None`.

- [ ] **Step 1: Testes que falham**

```python
def test_snapshot_leva_o_modelo_da_tabela(stage_context_com_db):
    ConfiguracaoModelosRepository(stage_context_com_db.db).gravar(_linha("producao", "claude", None))
    snap = StageProcessExecutor(stage=StageName.ROTEIRO, output_root=tmp)._snapshot(stage_context_com_db)
    assert snap.modelo_producao == ModeloProducao(provider="claude", modelo="claude-opus-5-5")

def test_sem_linha_snapshot_sem_modelo(stage_context_com_db):
    assert StageProcessExecutor(...)._snapshot(stage_context_com_db).modelo_producao is None

def test_ambiente_do_filho_ve_o_modelo(monkeypatch):
    env = {"FORGE_MODEL": "gpt-6.1-sol"}
    aplicar_modelo_no_ambiente(ModeloProducao(provider="claude", modelo="claude-opus-5-5"), env)
    assert env["FORGE_PROVIDER"] == "claude" and env["FORGE_MODEL"] == "claude-opus-5-5"

def test_todo_settings_do_filho_ve_o_modelo(monkeypatch):
    monkeypatch.setenv("FORGE_MODEL", "gpt-6.1-sol")
    aplicar_modelo_no_ambiente(ModeloProducao(provider="claude", modelo="claude-opus-5-5"))
    assert Settings(_env_file=None).resolved_model == "claude-opus-5-5"

def test_contexto_antigo_sem_campo_valida():
    RunSnapshot.model_validate_json(json_de_um_contexto_sem_modelo_producao)
```

- [ ] **Step 2:** `uv run pytest tests/executors -k "snapshot or ambiente or contexto" -q` — FAIL.
- [ ] **Step 3:** Implementar conforme Interfaces.
- [ ] **Step 4:** `uv run pytest tests/executors tests/services/test_executors_acceptance.py -q` — PASS.
- [ ] **Step 5: Commit** `feat: etapa usa o modelo da producao escolhido na tela`

---

### Task 5: Sessão da Mente presa ao modelo do preparo

**Files:**
- Modify: `src/forge/repositories/mente_canal.py:182-198` (`abrir_sessao(..., modelo, *, provider: str | None = None, preco: tuple[float, float] | None = None)`), `:438-446` (`sessao_resumo` devolve também `provider`, `preco_entrada_usd_mtok`, `preco_saida_usd_mtok`)
- Modify: `src/forge/services/mente_canal.py:80-145` (`_modelo_com_preco` devolve `(provider, modelo, preco)`; `preparar_conversa` só valida para sessão nova), `:329-385` (`_executar` aplica `aplicar_sessao_mente` antes de montar `Orcamento` e modelo, e usa essas settings no resto da execução)
- Test: `tests/services/test_mente_canal.py`, `tests/repositories/test_mente_canal.py`

**Interfaces:**
- Consumes: Task 2 (`aplicar_sessao_mente`), Task 3 (rotas e agendador já passam `settings` efetivas ao preparo e à execução).
- Produces: `_modelo_com_preco(settings) -> tuple[str, str, tuple[float, float]]` — provider, modelo resolvido, preço resolvido (`preco_usd_por_mtok`); `ValueError` como hoje sem preço.

- [ ] **Step 1: Testes que falham**

```python
def test_preparo_grava_provider_modelo_e_preco(repo):
    sid = preparar_ciclo(repo, Settings(_env_file=None), "UC1", "ciclo_manual", None)
    s = repo.sessao_resumo("UC1", sid)
    assert (s["provider"], s["modelo"], s["preco_entrada_usd_mtok"]) == ("claude", "claude-sonnet-5-5", 2.0)

def test_execucao_usa_a_sessao_nao_a_tabela(db, repo):
    sid = preparar_ciclo(repo, Settings(_env_file=None), "UC1", "ciclo_manual", None)
    # depois do preparo, settings passadas à execução dizem mente_canal_model="claude-opus-5-5"
    # o modelo construído (capturar via monkeypatch de build_mente_canal_model) recebe settings com
    # resolved_mente_canal_model == "claude-sonnet-5-5" e o Orcamento usa o preço (2.0, 10.0)

def test_conversa_reaberta_mantem_modelo_sem_preco_atual(repo):
    sid = preparar_conversa(repo, Settings(_env_file=None), "UC1", "c", "oi", None)
    sem_preco = Settings(_env_file=None, mente_canal_provider="openai", mente_canal_model="gpt-sem-preco")
    assert preparar_conversa(repo, sem_preco, "UC1", "c", "de novo", sid) == sid
```

- [ ] **Step 2:** `uv run pytest tests/services/test_mente_canal.py tests/repositories/test_mente_canal.py -q` — FAIL.
- [ ] **Step 3:** Implementar. Sessão antiga (`provider` nulo) segue com as settings recebidas.
- [ ] **Step 4:** `uv run pytest tests/services -k mente_canal -q && uv run pytest tests/api -k mente -q` — PASS.
- [ ] **Step 5: Commit** `feat: sessao da mente guarda o modelo do preparo`

---

### Task 6: Rotas `/api/configuracao/modelos`

**Files:**
- Create: `src/forge/api/routes/configuracao_modelos.py` (registrar em `create_app` com `prefix="/api"`)
- Test: `tests/api/test_configuracao_modelos.py`

**Interfaces:**
- Consumes: Tasks 2 e 3.
- Produces (todas exigem `conta_atual(request)`):
  - `GET /api/configuracao/modelos` → `{"producao": Escopo, "mente": Escopo, "opcoes": {"producao": {"providers": [...], "sugestoes": {provider: [modelos]}}, "mente": {...}, "chave_presente": {"anthropic": bool, "openai": bool}}}`, onde `Escopo = {provider, modelo, modelo_salvo, origem: "tela"|"env", atualizado_por_nome, atualizado_em}` e a mente acrescenta `preco_entrada_usd_mtok`, `preco_saida_usd_mtok`, `preco_da_tabela: bool`. Sugestões: `MODELO_PADRAO[p]`, chaves de `PRECOS_USD_POR_MTOK` para `claude`/`anthropic`, e para `lm-studio` os ids de `GET {lm_studio_base_url}/models` com `timeout=2.0` (falha = lista só com o padrão). `chave_presente` da produção conta a `FORGE_API_KEY` genérica só para o provider do `.env`; o da mente, só a chave específica.
  - `PUT /api/configuracao/modelos/{escopo}` corpo `{provider, modelo: str|null, preco_entrada_usd_mtok?: float, preco_saida_usd_mtok?: float}` → mesmo `Escopo`. Recusas: 422 (pydantic) para provider fora do escopo, modelo vazio/acima de 200, um preço sem o outro, preço `<= 0`, preço em `producao`; 409 `chave_ausente` (mensagem com a variável, ex. `Defina FORGE_ANTHROPIC_API_KEY no .env`); 409 `modelo_obrigatorio` (mente `openai` sem modelo); 409 `preco_obrigatorio` (mente, modelo resolvido fora de `PRECOS_USD_POR_MTOK` e sem preços). Grava com `atualizado_por=conta`, `atualizado_em=instante()` e loga `configuracao_modelo_alterada`.
  - `DELETE /api/configuracao/modelos/{escopo}` → 204; loga `configuracao_modelo_alterada` com `provider=None`.
  - Sem sessão: 401 como as outras rotas.

- [ ] **Step 1: Testes que falham** (`autenticar(client, services)` de `tests/api/conftest.py`)

```python
def test_get_sem_linha_vem_do_env(client, services):
    autenticar(client, services)
    corpo = client.get("/api/configuracao/modelos").json()
    assert corpo["producao"]["origem"] == "env" and "sk-" not in json.dumps(corpo)

def test_put_grava_e_get_reflete(client, services):
    autenticar(client, services)
    r = client.put("/api/configuracao/modelos/producao", json={"provider": "claude", "modelo": None})
    assert r.status_code == 200 and r.json()["modelo"] == "claude-opus-5-5" and r.json()["origem"] == "tela"

def test_put_chave_ausente(client, services):
    autenticar(client, services)
    r = client.put("/api/configuracao/modelos/producao", json={"provider": "anthropic", "modelo": None})
    assert r.status_code == 409 and r.json()["code"] == "chave_ausente"  # usar o campo de código que as rotas já devolvem

def test_put_mente_sem_preco(client, services):
    # settings com openai_api_key; {"provider": "openai", "modelo": "gpt-x"} -> 409 preco_obrigatorio
    # {"provider": "openai", "modelo": None} -> 409 modelo_obrigatorio
    # com {"preco_entrada_usd_mtok": 1, "preco_saida_usd_mtok": 4} -> 200

@pytest.mark.parametrize("corpo", [
    {"provider": "lm-studio", "modelo": None},                     # mente não aceita
    {"provider": "claude", "modelo": "   "},
    {"provider": "claude", "modelo": "x" * 201},
    {"provider": "claude", "modelo": None, "preco_entrada_usd_mtok": 1},
])
def test_put_mente_422(client, services, corpo): ...

def test_delete_volta_ao_env(client, services): ...
def test_sem_login_401(client): ...
```

- [ ] **Step 2:** `uv run pytest tests/api/test_configuracao_modelos.py -q` — FAIL.
- [ ] **Step 3:** Implementar a rota (validação de forma no pydantic; regras de chave/preço no código da rota com `ModelosEfetivos.settings()` atual como base).
- [ ] **Step 4:** Mesmo comando — PASS.
- [ ] **Step 5: Commit** `feat: rotas de configuracao de modelos`

---

### Task 7: Seção "Modelos" no painel

**Files:**
- Create: `web/lib/modelos.ts` (tipos da resposta da Task 6 e `fontesModelos: FontesModelos` com `ler()`, `salvar(escopo, corpo)`, `restaurar(escopo)` via `studioRequest` em `/api/configuracao/modelos`)
- Create: `web/components/modelos-config.tsx` (`export function ModelosConfig({ fontes = fontesModelos }: { fontes?: FontesModelos })`)
- Modify: `web/components/screens.tsx:188-210` (`ServicesScreen` renderiza `<ModelosConfig />` logo depois do `PageHeader`)
- Test: `web/components/modelos-config.test.tsx`

**Interfaces:**
- Consumes: Task 6 (forma exata do JSON).
- Produces: `ModelosConfig` com dois formulários independentes ("Produção (pesquisa, roteiro, revisão, embalagem)" e "Mente do canal"), cada um com `<select>` de provider, `<input list=...>` de modelo (vazio = padrão), linha de origem ("Do .env" ou "Alterado por {nome} em {data}"), botões "Salvar" e "Voltar ao .env" (este só com `origem === "tela"`). Mente: campos de preço visíveis quando o modelo digitado não está nas sugestões de preço e obrigatórios aí. Provider sem chave: aviso `Defina FORGE_<PROVIDER>_API_KEY no .env.` Textos fixos: "Vale a partir da próxima etapa ou sessão. O que está rodando termina com o modelo atual." e, na Mente, "Conversas já abertas seguem com o modelo em que começaram." Sucesso em `role="status"` ("Modelo salvo."); erro com o código HTTP legível, como em `mente-experimentos.tsx`.

- [ ] **Step 1: Testes que falham** (vitest + Testing Library, fonte falsa)

```tsx
it("mostra o modelo efetivo e a origem", async () => { /* ler() -> producao codex/env; espera "gpt-6.1-sol" e "Do .env" */ });
it("salvar chama a fonte com provider e modelo nulo quando vazio", async () => { /* troca para claude, apaga modelo, clica Salvar -> salvar("producao", {provider:"claude", modelo:null}); status "Modelo salvo." */ });
it("mente fora da tabela exige preço", async () => { /* digita "gpt-x" em openai -> campos de preço required */ });
it("avisa provider sem chave", async () => { /* chave_presente.anthropic=false, seleciona anthropic -> texto FORGE_ANTHROPIC_API_KEY */ });
it("mostra erro 409 legível", async () => { /* salvar rejeita ApiError 409 chave_ausente -> mensagem visível */ });
it("Voltar ao .env só aparece com origem tela e chama restaurar", async () => {});
```

- [ ] **Step 2:** `cd web && npx vitest run components/modelos-config.test.tsx` — FAIL.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** `cd web && npx vitest run && npx tsc --noEmit && npx eslint .` — PASS.
- [ ] **Step 5: Commit** `feat(painel): escolha de modelos na tela Servicos`

---

### Task 8: Documentação e verificação final

**Files:**
- Modify: `CLAUDE.md` (seção Providers: sem `FORGE_REVIEW_*`, a tabela `configuracao_modelos`, `ModelosEfetivos`, `RunSnapshot.modelo_producao`, sessão da Mente com provider/modelo/preço, a seção "Modelos" em Serviços; Commands: nota de que o Studio vence o `.env` quando há escolha na tela)

- [ ] **Step 1:** Atualizar `CLAUDE.md`.
- [ ] **Step 2:** `uv run pytest -q` — PASS completo; `cd web && npx vitest run` — PASS.
- [ ] **Step 3:** `rg "review_provider|review_model|FORGE_REVIEW" src web CLAUDE.md` — sem resultado.
- [ ] **Step 4: Commit** `docs: modelos escolhidos pela tela`
