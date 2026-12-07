# Mente — Fase 1: Variedade dos longos — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fazer com que nenhum vídeo longo gerado pela Mente repita eixo ou autor além do rodízio, nem repita assunto ou família de assunto, sem perder o vídeo do dia.

**Architecture:** Toda a regra mora no código da Mente, não no prompt. Um histórico de longos por canal é lido do banco, das pastas das execuções e do catálogo. Um juiz de novidade (chamada de modelo estruturada) classifica eixo e família e reprova repetição de assunto; o rodízio de eixo e autor é conferido por código. `verificar_tema` julga antes de buscar no acervo e guarda o veredicto; `gerar_video` reconfere as travas na transação que cria a run e grava o eixo e as passagens verificadas no snapshot. O pipeline do roteiro usa esse eixo e começa a pesquisa por essas passagens. A reserva pelo acervo é uma leitura nova que entrega à Mente os livros menos usados.

**Tech Stack:** Python 3.13, pydantic v2, SQLite (`Database`, migrações em `repositories/migrations.py`), LangGraph (`orchestration/graph.py`), `invoke_structured` (`llms/model.py`), httpx (`services/acervo.py`), pytest; painel Next.js + vitest.

**Spec:** [docs/superpowers/specs/2026-12-07-mente-agentes-variedade-design.md](../specs/2026-12-07-mente-agentes-variedade-design.md), seção "Fase 1: Variedade dos longos".

## Global Constraints

- Prefixo `mente_canal` em tabelas, módulos e variáveis novos.
- Migração nova é a **v22** (`LATEST_SCHEMA_VERSION = 22`, `_upgrade_v21_to_v22`).
- Padrões novos de `Settings` (copiados da spec): `mente_canal_max_eixo_seguidos = 2`, `mente_canal_max_autor_na_janela = 2`, `mente_canal_janela_autor = 7`, `mente_canal_janela_familia = 5`, `mente_canal_dias_tema_falho = 7`. Decisões deste plano: `mente_canal_max_julgamentos = 8` (chamadas do juiz por execução) e `mente_canal_reserva_livros = 8`.
- Códigos de recusa novos (`RecusaRegra`): `eixo_repetido`, `autor_repetido`, `tema_parecido`, `familia_repetida`, `limite_julgamentos`.
- Chamada de modelo **nunca** roda dentro de `db.transaction(...)`.
- Vale só para vídeo **longo**. Short derivado (`aprovar_short`) não passa por nada disto.
- Nenhuma regra toca run sem a marca `mente_canal` no snapshot, exceto como **leitura** no histórico.
- Testes sem rede, com modelo e acervo falsos; efeitos externos entram por `ExecutoresMente`.
- Logs com `structlog` (`get_logger(__name__)`), chave=valor, sem f-string. Nomes de domínio e logs em português.
- Toda chave nova no snapshot da run precisa ser retirada em `PreparationExecutor._snapshot_input` (o `StudioPreset` é estrito; esquecer isso já derrubou toda run da Mente uma vez).

## Decisões deste plano (a spec deixou ao construtor)

- **Onde fica o histórico:** calculado na leitura (runs, snapshot, `02-plan*.md`, `video/citacoes.json`, `catalogo_canal`). Só a **família** é gravada, numa tabela v22, porque vem de modelo.
- **Eixo declarado vai em `verificar_tema`**, onde o juiz roda (campo `eixo` obrigatório em `VerificarTema`). `gerar_video` não recebe eixo: usa o registro da verificação. É o mesmo efeito da spec ("o eixo declarado é só reserva quando o juiz falha") com um ponto de entrada só.
- **`gerar_video` ganha `origem`** (`estudo`, `analise`, `reserva_acervo`, `criador`), obrigatória.
- **Modelo do juiz e do rotulador:** o da Produção (`build_chat_model(settings)`), como o juiz de relevância. No LM Studio, vai pelo broker (`montar_broker(settings).exclusivo("llm")`), igual a `julgar` em `executores_reais`.
- **Lista que o juiz vê:** no máximo 60 longos, do mais novo ao mais antigo; tema e título cortados em 120 caracteres cada.
- **Autores na reserva:** `/books` não traz autores; `/books/{id}` traz. A reserva busca o detalhe só dos candidatos, até `3 * mente_canal_reserva_livros` chamadas.
- **Rotulador que falha:** log `mente_canal_familias_nao_rotuladas`. Item sem família fica fora da janela de família (não trava nada) e o rótulo é tentado de novo na próxima leitura.
- **Juiz ausente nos executores** (`julgar_novidade is None`, caso dos testes antigos): tratado como juiz que falhou ("não julgada"), sem nova tentativa.

## Review Focus

1. **Canal sem nenhum longo no histórico** (instalação nova, canal novo): nenhuma trava ativa, o juiz recebe lista vazia, a reserva lista os livros na ordem do catálogo e `gerar_video` funciona. Teste na Task 3 (`historico` vazio) e na Task 7 (`estado_variedade` com canal vazio).
2. **Run antiga da Mente em produção, sem a chave `variedade` no snapshot e sem `02-plan`:** entra no histórico só com tema e título; não quebra a leitura nem trava eixo. Teste na Task 3.
3. **Artefato ilegível** (`citacoes.json` com JSON quebrado, `02-plan` sem frontmatter, snapshot ilegível): o item entra sem eixo ou autores e o log `mente_canal_historico_ilegivel` é gravado; nunca levanta. Teste na Task 3.
4. **Mesmo tema verificado duas vezes na execução com resultados diferentes** (primeiro travado pelo autor, depois liberado com outras consultas): vale o último registro. Teste na Task 6.
5. **Conversa da Mente gera vídeo:** a regra vale igual (passa por `PlanoMente`); o registro da verificação vive na instância, como hoje. Teste na Task 6 (`gerar_video` com `pedido=False` e `sessao_id` de conversa).

---

### Task 1: Domínio da variedade (puro) e configuração

**Files:**
- Create: `src/forge/domain/mente_canal_variedade.py`
- Modify: `src/forge/infrastructure/config.py` (bloco `mente_canal_*`, perto de `mente_canal_max_verificacoes`)
- Test: `tests/domain/test_mente_canal_variedade.py`

**Interfaces:**
- Produces:
  - `EixoPauta = Literal["estoicismo", "autoconhecimento", "niilismo-absurdo", "etica-digital-ia", "sem_eixo"]` (reusa `Eixo` de `domain/models.py` + `"sem_eixo"`).
  - `OrigemPauta = Literal["estudo", "analise", "reserva_acervo", "criador"]`.
  - `@dataclass(frozen=True) ItemHistorico`: `chave: str` (run id, ou `"yt:<video_id>"` para vídeo do catálogo sem run), `tema: str`, `titulo: str`, `eixo: str | None`, `familia: str | None`, `autores: dict[str, int]`, `quando: datetime`, `conta_no_rodizio: bool` (falso para run falha recente), `run_id: str | None`.
  - `autores_principais(contagem: dict[str, int]) -> frozenset[str]`: os de contagem máxima; vazio para contagem vazia.
  - `@dataclass(frozen=True) Travas`: `eixos_travados: frozenset[str]`, `autores_travados: frozenset[str]`, `familias_recentes: tuple[str, ...]` (ordem do mais novo).
  - `calcular_travas(historico: list[ItemHistorico], *, max_eixo_seguidos: int, max_autor: int, janela_autor: int, janela_familia: int) -> Travas`. `historico` vem do mais novo ao mais antigo; só itens com `conta_no_rodizio` entram.
  - `conferir_travas(travas: Travas, *, eixo: str, autores: dict[str, int], familia: str | None) -> tuple[str, str] | None`: devolve `(codigo, mensagem)` da primeira trava, na ordem `eixo_repetido`, `familia_repetida`, `autor_repetido`; `None` se liberada.
  - `normalizar_familia(rotulo: str) -> str`: `" ".join(rotulo.split()).casefold()`.

Regras exatas de `calcular_travas`:
- **Eixo:** pegue os itens com `eixo` não nulo, em ordem; se os primeiros `max_eixo_seguidos` existem e têm todos o mesmo eixo, esse eixo está travado. `sem_eixo` é um valor como os outros.
- **Autor:** entre os primeiros `janela_autor` itens com `autores` não vazio, conte em quantos cada autor está em `autores_principais(item.autores)`; contagem `>= max_autor` trava o autor.
- **Família:** `familias_recentes` = famílias normalizadas não nulas dos primeiros `janela_familia` itens (todos os itens com `conta_no_rodizio`, com ou sem família; item sem família ocupa a posição e não trava).

- [ ] **Step 1: Write the failing tests**

```python
def _item(chave, eixo=None, familia=None, autores=None, dias=0, conta=True):
    return ItemHistorico(chave=chave, tema=chave, titulo=chave, eixo=eixo, familia=familia,
                         autores=autores or {}, quando=BASE - timedelta(days=dias),
                         conta_no_rodizio=conta, run_id=chave)

def test_dois_seguidos_do_mesmo_eixo_travam():
    t = calcular_travas([_item("a", "estoicismo"), _item("b", "estoicismo", dias=1)], **PADRAO)
    assert t.eixos_travados == {"estoicismo"}

def test_eixo_intercalado_nao_trava():
    h = [_item("a", "estoicismo"), _item("b", "autoconhecimento", dias=1), _item("c", "estoicismo", dias=2)]
    assert calcular_travas(h, **PADRAO).eixos_travados == frozenset()

def test_item_sem_eixo_e_pulado_na_sequencia():
    h = [_item("a", "estoicismo"), _item("b", None, dias=1), _item("c", "estoicismo", dias=2)]
    assert calcular_travas(h, **PADRAO).eixos_travados == {"estoicismo"}

def test_autor_principal_duas_vezes_em_sete_trava():
    h = [_item("a", autores={"Epictetus": 5, "Plutarch": 1}),
         _item("b", autores={"Epictetus": 3}, dias=1), _item("c", autores={"Kant": 2}, dias=2)]
    assert calcular_travas(h, **PADRAO).autores_travados == {"Epictetus"}

def test_empate_conta_todos_os_empatados():
    assert autores_principais({"A": 2, "B": 2, "C": 1}) == {"A", "B"}

def test_autor_fora_da_janela_nao_trava():
    h = [_item(str(i), autores={"Kant": 1}, dias=i) for i in range(7)] + [
        _item("x", autores={"Epictetus": 1}, dias=8), _item("y", autores={"Epictetus": 1}, dias=9)]
    assert "Epictetus" not in calcular_travas(h, **PADRAO).autores_travados

def test_familia_recente_e_normalizada():
    h = [_item("a", familia="Relações  do dia a dia"), _item("b", familia=None, dias=1)]
    assert calcular_travas(h, **PADRAO).familias_recentes == ("relações do dia a dia",)

def test_run_falha_recente_nao_conta_no_rodizio():
    h = [_item("a", "estoicismo", conta=False), _item("b", "estoicismo", dias=1),
         _item("c", "autoconhecimento", dias=2)]
    assert calcular_travas(h, **PADRAO).eixos_travados == frozenset()

def test_conferir_ordem_das_travas():
    t = Travas(frozenset({"estoicismo"}), frozenset({"Epictetus"}), ("trabalho",))
    assert conferir_travas(t, eixo="estoicismo", autores={"Epictetus": 3}, familia="trabalho")[0] == "eixo_repetido"
    assert conferir_travas(t, eixo="autoconhecimento", autores={"Epictetus": 3}, familia="Trabalho")[0] == "familia_repetida"
    assert conferir_travas(t, eixo="autoconhecimento", autores={"Epictetus": 3}, familia=None)[0] == "autor_repetido"
    assert conferir_travas(t, eixo="autoconhecimento", autores={"Kant": 3}, familia="morte") is None

def test_settings_padroes():
    s = Settings(_env_file=None)
    assert (s.mente_canal_max_eixo_seguidos, s.mente_canal_max_autor_na_janela, s.mente_canal_janela_autor,
            s.mente_canal_janela_familia, s.mente_canal_dias_tema_falho, s.mente_canal_max_julgamentos,
            s.mente_canal_reserva_livros) == (2, 2, 7, 5, 7, 8, 8)
```

`PADRAO = dict(max_eixo_seguidos=2, max_autor=2, janela_autor=7, janela_familia=5)`. A mensagem de `conferir_travas` cita o eixo, a família ou o autor que travou.

- [ ] **Step 2: Run to verify they fail**

Run: `uv run pytest tests/domain/test_mente_canal_variedade.py -v`
Expected: FAIL (`ModuleNotFoundError: forge.domain.mente_canal_variedade`).

- [ ] **Step 3: Implement** `domain/mente_canal_variedade.py` (sem I/O) e os sete campos em `Settings` com `Field(..., ge=1)`, comentário de uma linha explicando o grupo ("rodízio e novidade dos longos da Mente").

- [ ] **Step 4: Run to verify they pass**

Run: `uv run pytest tests/domain/test_mente_canal_variedade.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/forge/domain/mente_canal_variedade.py src/forge/infrastructure/config.py tests/domain/test_mente_canal_variedade.py
git commit -m "feat(mente): regras puras de rodizio e familia dos longos"
```

---

### Task 2: Tabela de famílias (v22) e repositório

**Files:**
- Modify: `src/forge/repositories/migrations.py` (v22), `src/forge/repositories/schema.py` se ele fixar a versão
- Create: `src/forge/repositories/mente_canal_variedade.py`
- Test: `tests/repositories/test_mente_canal_variedade.py`, `tests/repositories/test_migrations.py`

**Interfaces:**
- Produces:
  - Tabela `mente_canal_familias (canal_id TEXT NOT NULL, chave TEXT NOT NULL, familia TEXT NOT NULL CHECK(length(familia) BETWEEN 1 AND 80), rotulada_em TEXT NOT NULL, PRIMARY KEY (canal_id, chave))`.
  - `class FamiliasRepository(db)`: `familias(canal: str) -> dict[str, str]` (chave para família) e `gravar(canal: str, rotulos: dict[str, str], *, conn=None) -> None` (UPSERT; com `conn`, usa a transação de quem chama; família normalizada por `normalizar_familia` e cortada em 80).

- [ ] **Step 1: Write the failing tests**: `test_migracao_v22_cria_tabela_familias` (base nova e base v21 migrada têm a tabela e `LATEST_SCHEMA_VERSION == 22`); `test_gravar_e_ler_familias` (grava `{"r1": "Relações do Dia a Dia"}`, lê `{"r1": "relações do dia a dia"}`); `test_gravar_de_novo_substitui`; `test_familias_sao_por_canal`; `test_gravar_na_transacao_de_quem_chama` (gravar com `conn` dentro de `db.transaction(immediate=True)` que depois levanta: nada fica gravado).
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/repositories/test_mente_canal_variedade.py tests/repositories/test_migrations.py -v` → FAIL.
- [ ] **Step 3: Implement** a migração e o repositório, no estilo de `repositories/mente_canal_plano.py`.
- [ ] **Step 4: Run to verify they pass** — mesmo comando → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): tabela de familias de assunto dos longos (v22)"`.

---

### Task 3: Histórico de longos do canal

**Files:**
- Create: `src/forge/services/mente_canal_variedade.py`
- Test: `tests/services/test_mente_canal_variedade.py`

**Interfaces:**
- Consumes: `ItemHistorico`, `FamiliasRepository.familias` (Tasks 1–2); `ler_tese` de `services/artefatos.py` (devolve `(tese, eixo)` do último `02-plan`).
- Produces: `historico_longos(db, runs_dir: Path, canal: str, *, agora: datetime, dias_tema_falho: int, conn=None) -> list[ItemHistorico]`, do mais novo ao mais antigo, até 60 itens.

Regras:
- **Runs:** `runs` do canal, longas (`formato` do snapshot ausente ou `"longo"`), qualquer `is_read_only`. Status `cancelled` fica de fora. Status `failed` entra só se `finished_at` está a menos de `dias_tema_falho` dias de `agora`, com `conta_no_rodizio=False`. As demais entram com `conta_no_rodizio=True`.
- **Tema e título:** `videos.tema`; título da pauta (`pauta_aprovada.titulo`) ou o tema.
- **Eixo e autores:** se a run tem `video/citacoes.json`, autores = contagem de `autores` de cada entrada (uma entrada pode somar a mais de um autor); senão, `snapshot["variedade"]["autores"]` quando existir. Eixo = `ler_tese(run_dir)[1]` quando o plano existe; senão `snapshot["variedade"]["eixo"]`; senão `None`. `sem_eixo` gravado no snapshot conta como `"sem_eixo"`; plano sem eixo numa run com plano conta como `"sem_eixo"`.
- **Catálogo:** linhas de `catalogo_canal` do canal com `run_id` nulo e formato `longo` em `mente_canal_formatos_video` entram com chave `"yt:<video_id>"`, tema e título = `titulo`, `quando` = `publicado_em`, sem eixo nem autores. Sem linha de formato, o vídeo fica de fora (não se sabe se é longo).
- **Família:** de `FamiliasRepository.familias(canal)` pela chave.
- **Data:** `runs.created_at` para run; `publicado_em` para catálogo.
- **Ilegível:** snapshot, `citacoes.json` ou plano ilegíveis levam ao log `mente_canal_historico_ilegivel` (com `chave` e `motivo`) e o item segue sem o campo.

- [ ] **Step 1: Write the failing tests** (montar runs com `ControlPlaneService.enfileirar`, como `_run` em `tests/services/test_mente_canal_plano.py`; escrever `02-plan-r1.md` com frontmatter `eixo:` e `video/citacoes.json` no `tmp_path`):
  - `test_historico_vazio` → `[]`.
  - `test_run_concluida_usa_plano_e_citacoes`: eixo `estoicismo` do plano; autores `{"Epictetus": 2, "Marcus Aurelius": 1}`.
  - `test_run_em_producao_usa_snapshot_variedade`.
  - `test_run_antiga_sem_artefatos_entra_so_com_tema` (eixo e autores vazios, sem erro).
  - `test_run_falha_recente_nao_conta_e_antiga_some` (falha há 2 dias: `conta_no_rodizio=False`; falha há 8 dias: ausente).
  - `test_short_e_cancelada_ficam_de_fora`.
  - `test_video_do_catalogo_sem_run_entra_com_titulo` (com linha `longo` em `mente_canal_formatos_video`; sem a linha, ausente).
  - `test_citacoes_ilegivel_nao_quebra` (log capturado com `structlog.testing.capture_logs`).
  - `test_ordem_do_mais_novo_e_teto_de_60`.
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/services/test_mente_canal_variedade.py -v` → FAIL.
- [ ] **Step 3: Implement** `historico_longos`.
- [ ] **Step 4: Run to verify they pass** → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): historico de longos do canal para a variedade"`.

---

### Task 4: Juiz de novidade e rotulador de famílias (agente)

**Files:**
- Create: `src/forge/agents/mente_canal_novidade.py`, `src/forge/prompts/mente_canal_novidade.md`, `src/forge/prompts/mente_canal_familias.md`
- Test: `tests/agents/test_mente_canal_novidade.py`

**Interfaces:**
- Consumes: `ItemHistorico`, `EixoPauta` (Task 1); `invoke_structured` (`llms/model.py`); `load_prompt`; `resumo_eixos()` (`skills/loader.py`).
- Produces:
  - `class PautaCandidata(BaseModel)`: `tema: str`, `titulo: str = ""`, `promessa: str = ""`.
  - `class VereditoNovidade(BaseModel)`: `eixo: EixoPauta`, `familia: str` (1–80), `mesmo_assunto_de: str | None` (a `chave` do item parecido, ou `None`), `motivo: str` (até 500).
  - `julgar_novidade(model, candidata: PautaCandidata, historico: list[ItemHistorico], *, janela_familia: int) -> VereditoNovidade`.
  - `class RotulosFamilia(BaseModel)`: `rotulos: dict[str, str]`.
  - `rotular_familias(model, itens: list[ItemHistorico], familias_existentes: list[str]) -> dict[str, str]` (chave para família).

O prompt do juiz recebe: o resumo de eixos; as famílias já usadas pelo canal (distintas, de `historico`), com a ordem "reuse uma delas sempre que servir; só crie rótulo novo quando nenhuma serve"; os primeiros `janela_familia` itens marcados como **recentes**, com família; o resto só com chave, tema e título (cortados em 120). Define "mesmo assunto" e "família" com os exemplos da spec ("voltar atrás num convite" depois de "voltar atrás depois de aceitar um convite" é mesmo assunto; "recusar um convite" depois de "responder a mensagem do trabalho" é mesma família, "relações e comunicação do dia a dia"). O juiz **não** decide família repetida: só rotula. Quem trava é `conferir_travas`. O rotulador recebe tema e título dos itens sem família e as famílias existentes, com a mesma regra de reuso.

- [ ] **Step 1: Write the failing tests** com um modelo falso no padrão de `_ModeloQueEspiaOJuiz` (`tests/agents/test_research.py`): guarda o prompt e devolve um objeto fixo.
  - `test_juiz_recebe_familias_existentes_e_recentes` (o prompt contém as famílias e a marca de recentes só nos 5 primeiros).
  - `test_juiz_corta_tema_e_titulo_em_120`.
  - `test_juiz_devolve_veredito` (o objeto do modelo volta como está).
  - `test_mesmo_assunto_de_desconhecido_vira_none` (chave que não está no histórico é descartada).
  - `test_rotulador_so_rotula_os_pedidos` (chave devolvida fora da lista é descartada; família normalizada).
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/agents/test_mente_canal_novidade.py -v` → FAIL.
- [ ] **Step 3: Implement** os dois agentes e os dois prompts (`etapa="mente_canal"`, `subfase="novidade"` e `"familias"` em `invoke_structured`).
- [ ] **Step 4: Run to verify they pass** → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): juiz de novidade e rotulador de familias"`.

---

### Task 5: Executores reais (juiz, rotulador e detalhe de livro)

**Files:**
- Modify: `src/forge/services/acervo.py` (método novo), `src/forge/services/mente_canal_plano.py` (`ExecutoresMente`, `executores_reais`)
- Test: `tests/services/test_acervo.py`, `tests/services/test_mente_canal_plano.py` (só os falsos)

**Interfaces:**
- Consumes: `julgar_novidade`, `rotular_familias` (Task 4).
- Produces:
  - `Acervo.livro(book_id: int) -> Livro` (`GET /books/{id}`; 404 levanta `KeyError`; rede fora levanta `AcervoIndisponivel`, como `buscar`).
  - Campos novos, **opcionais com padrão `None`**, no fim de `ExecutoresMente` (para não quebrar quem monta o dataclass hoje):
    - `julgar_novidade: Callable[[PautaCandidata, list[ItemHistorico], int], VereditoNovidade] | None = None`
    - `rotular_familias: Callable[[list[ItemHistorico], list[str]], dict[str, str]] | None = None`
    - `detalhe_livro: Callable[[int], Livro] | None = None`
  - `executores_reais` preenche os três: juiz e rotulador com `build_chat_model(settings)`, pelo broker no LM Studio (mesmo padrão de `julgar`); `detalhe_livro` com o mesmo cliente do acervo já reaproveitado.
  - Em `Falsos` (testes): campos `novidade` (callable ou `None`), `novidade_erro`, `rotulos` (callable ou `None`), `detalhes` (`dict[int, Livro]`) e as listas que registram as chamadas.

- [ ] **Step 1: Write the failing tests**: `test_livro_traz_autores` (MockTransport devolvendo o JSON de `/books/7514` com `authors`); `test_livro_inexistente_levanta_keyerror`; `test_executores_reais_tem_juiz_e_detalhe` (monta `executores_reais` com `Settings(_env_file=None)` e confere que os três campos não são `None`, sem chamar nenhum).
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/services/test_acervo.py tests/services/test_mente_canal_plano.py -k "livro or executores_reais" -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run to verify they pass**, e a suíte da Mente inteira continua verde: `uv run pytest tests/services -k mente_canal -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): executores do juiz de novidade e detalhe de livro"`.

---

### Task 6: `verificar_tema` julga primeiro; `gerar_video` confere e grava

**Files:**
- Modify: `src/forge/domain/mente_canal_plano.py` (`VerificarTema`, `NovaPautaMente`), `src/forge/services/mente_canal_plano.py` (`PlanoMente`), `src/forge/services/mente_canal_ferramentas.py` (descrições de `verificar_tema` e `gerar_video`)
- Test: `tests/services/test_mente_canal_plano.py`

**Interfaces:**
- Consumes: Tasks 1–5.
- Produces:
  - `VerificarTema`: campos novos `eixo: EixoPauta` (obrigatório, o eixo que a Mente acha que é), `titulo: Curto = ""`, `promessa: Texto = ""`.
  - `NovaPautaMente`: campo novo `origem: OrigemPauta` (obrigatório). `pauta()` continua excluindo os campos que não são da pauta (incluir `origem` no `exclude`).
  - `@dataclass Verificacao` interna de `PlanoMente`: `eixo`, `familia: str | None`, `autores: dict[str, int]`, `julgada: bool`, `motivo: str`, `passagens: list[Passagem]`.
  - `PlanoMente._verificados: dict[str, Verificacao]` substitui `_temas_verificados` (chave = `_normalizar(tema)`); o último registro do mesmo tema vence.
  - `PlanoMente._julgamentos: int` (chamadas ao juiz na execução).
  - Snapshot da run longa ganha `"variedade": {"eixo", "familia", "autores", "autores_principais": [...], "origem", "novidade": "julgada" | "nao_julgada", "motivo", "passagens": [Passagem.model_dump() ...]}`.

Fluxo de `verificar_tema` (nesta ordem):
1. Monta o histórico rotulado por `PlanoMente._historico_rotulado() -> list[ItemHistorico]`: lê `historico_longos` e, se algum item não tem família, manda **todos** os sem família numa chamada só ao `rotular_familias` (se existir), com as famílias já existentes; grava com `FamiliasRepository.gravar` e relê. Falha do rotulador só loga (`mente_canal_familias_nao_rotuladas`). O mesmo helper serve `estado_variedade` (Task 7), então o preenchimento roda antes da primeira leitura da variedade ou do primeiro veredicto.
2. Teto do juiz: `_julgamentos >= mente_canal_max_julgamentos` levanta `RecusaRegra("limite_julgamentos", ...)` dizendo para parar e relatar.
3. Juiz: com `julgar_novidade`, até 2 tentativas (`_julgamentos` sobe em cada uma). Sucesso: eixo e família do veredicto; `mesmo_assunto_de` não nulo levanta `RecusaRegra("tema_parecido", ...)` citando tema e título do item parecido e o motivo. Falha nas duas, ou executor ausente: eixo = `e.eixo`, família `None`, `julgada=False`, log `mente_canal_novidade_nao_julgada`.
4. Travas sem autor: `conferir_travas(travas, eixo=..., autores={}, familia=...)`; `eixo_repetido` ou `familia_repetida` levantam `RecusaRegra` **antes** de qualquer consulta ao acervo e **sem** incrementar `_verificacoes`.
5. Teto de verificações e busca no acervo, como hoje.
6. Com `sustentado`, autores = contagem de `authors` das passagens aprovadas; a saída ganha `variedade: {eixo, familia, autores_principais, julgada, liberada, trava}` (`trava` = código de `autor_repetido` ou `None`). Grava `Verificacao` só se `sustentado`, mesmo travada pelo autor (`gerar_video` recusa depois).

Fluxo de `gerar_video`, além do que já faz:
- Sem `Verificacao` para o tema: `tema_nao_verificado` (como hoje).
- **Dentro de `criar_run`** (a transação): relê o histórico com `conn=conn` (sem rotular: família ausente aqui não trava), recalcula as travas e chama `conferir_travas` com eixo, autores e família da verificação; qualquer trava levanta `RecusaRegra` com o código.
- Toda recusa de trava (em `verificar_tema` ou aqui) diz o que travou e o que está livre: os eixos livres e, para autor, os autores travados. Grava a família com `FamiliasRepository.gravar(..., conn=conn)` sob a chave do run id novo, e o snapshot com a chave `variedade`.
- Nenhuma chamada de modelo dentro de `criar_run`.
- A resposta ganha `eixo`, `familia` e `novidade`.

- [ ] **Step 1: Write the failing tests** (atualizar `_verificar` para passar `eixo="autoconhecimento"`, e `_pauta` para `origem="reserva_acervo"`; os testes existentes continuam verdes):
  - `test_tema_parecido_recusa_antes_do_acervo` (juiz falso devolve `mesmo_assunto_de` de um item; `falsos.consultas == []`; `_verificacoes == 0`).
  - `test_familia_recente_recusa_antes_do_acervo` (histórico com a família `trabalho` no item mais novo; juiz devolve `trabalho`).
  - `test_eixo_do_juiz_vence_o_declarado` (declarado `autoconhecimento`, juiz diz `estoicismo`, dois últimos longos `estoicismo` → `eixo_repetido`).
  - `test_juiz_falha_duas_vezes_usa_eixo_declarado_e_nao_trava_familia` (`novidade == "nao_julgada"` no snapshot; família `None`; geração passa).
  - `test_teto_de_julgamentos` (nona chamada levanta `limite_julgamentos`).
  - `test_autor_travado_sai_na_verificacao_e_gerar_recusa` (passagens só de `Epictetus`, histórico com Epictetus principal em 2 dos últimos 7; saída `liberada: False, trava: "autor_repetido"`; `gerar_video` levanta `autor_repetido`).
  - `test_mesmo_tema_verificado_de_novo_vale_o_ultimo` (Review Focus 4).
  - `test_conversa_gera_com_as_mesmas_regras` (Review Focus 5: `sessao_id` de uma sessão `conversa`, mesmo resultado de trava).
  - `test_snapshot_leva_variedade_e_passagens` (eixo, família, autores, origem e as passagens completas da verificação).
  - `test_familia_gravada_na_transacao_da_run` (`FamiliasRepository(db).familias(C)[run_id] == família`).
  - `test_trava_conferida_na_transacao` (no padrão de `test_limite_conferido_na_transacao_que_cria_a_run`: um longo de mesmo eixo criado entre a verificação e a geração faz `gerar_video` recusar `eixo_repetido`).
  - `test_rotulos_ausentes_sao_preenchidos_antes_do_juiz` (rotulador chamado uma vez com os itens recentes sem família; com rotulador levantando, o juiz roda e a família não trava).
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/services/test_mente_canal_plano.py -v` → os novos FAIL.
- [ ] **Step 3: Implement** em `PlanoMente` e atualizar as descrições das ferramentas: `verificar_tema` cita `eixo` obrigatório, o julgamento antes da busca, as recusas novas e que pauta barrada pelo juiz não gasta verificação; `gerar_video` cita `origem` e as recusas `eixo_repetido`, `autor_repetido`, `familia_repetida`, `tema_parecido`.
- [ ] **Step 4: Run to verify they pass** — `uv run pytest tests/services -k mente_canal -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): rodizio e juiz de novidade na verificacao e na geracao"`.

---

### Task 7: Leitura `estado_variedade` (reserva pelo acervo) e causa da falta de vídeo

**Files:**
- Modify: `src/forge/services/mente_canal_plano.py` (`PlanoMente.estado_variedade`), `src/forge/services/mente_canal_ferramentas.py` (ferramenta nova, `PEDIDO_VIDEO`), `src/forge/services/mente_canal.py` (`CAUSAS_DA_FALTA_DE_VIDEO`)
- Test: `tests/services/test_mente_canal_plano.py`, `tests/services/test_mente_canal_ferramentas.py`, `tests/services/test_mente_canal.py`

**Interfaces:**
- Consumes: Tasks 1–6.
- Produces:
  - `PlanoMente.estado_variedade() -> dict` com `eixos_travados`, `eixos_livres` (os de `EixoPauta` fora dos travados), `autores_travados`, `familias_recentes`, `ultimos` (tema, eixo, família e autores principais dos últimos `janela_familia` longos) e `reserva` (lista de `{titulo, autores, idiomas, assuntos, usado_em}`; `usado_em` nulo para nunca usado).
  - Ferramenta `estado_variedade` (entrada `EntradaVazia`), **sem cota**, em toda sessão (também pausada), incluída em `PEDIDO_VIDEO`, fora de `ESCRITA`. Descrição diz para chamá-la antes de escolher tema, que o código barra o que ela lista como travado, e leva `AVISO_DADOS`.
  - `CAUSAS_DA_FALTA_DE_VIDEO` ganha `eixo_repetido`, `autor_repetido`, `tema_parecido`, `familia_repetida`, `limite_julgamentos`.

Regras da reserva:
- Uso de cada livro: `book_id` das entradas de `video/citacoes.json` dos longos do histórico; `usado_em` = data do longo mais recente que o citou.
- Ordem: nunca usados primeiro (na ordem do catálogo), depois do uso mais antigo ao mais recente.
- Autores pelo `detalhe_livro`, só dos candidatos, na ordem, até `3 * mente_canal_reserva_livros` chamadas; livro com autor travado é pulado; detalhe que falha deixa o livro com autores vazios (não é pulado).
- Corta em `mente_canal_reserva_livros` livros, cada campo cortado como em `catalogo_acervo`, e a saída inteira abaixo de `_CATALOGO_BYTES`.
- Acervo fora do ar: `RecusaRegra("acervo_indisponivel", ...)`, como `catalogo_acervo`.

- [ ] **Step 1: Write the failing tests**:
  - `test_estado_variedade_canal_vazio` (Review Focus 1: nada travado; reserva na ordem do catálogo).
  - `test_reserva_poe_nunca_usados_primeiro_e_pula_autor_travado`.
  - `test_reserva_respeita_teto_de_detalhes` (com `detalhe_livro` contando chamadas).
  - `test_estado_variedade_existe_pausada_e_no_pedido` (em `test_mente_canal_ferramentas.py`, no padrão dos testes de `PEDIDO_VIDEO`).
  - `test_causa_familia_repetida_no_erro_da_sessao` (em `test_mente_canal.py`, no padrão do teste existente de `tema_nao_verificado`).
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/services -k "variedade or causa" -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run to verify they pass** — `uv run pytest tests/services -k mente_canal -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): estado da variedade e reserva pelo acervo"`.

---

### Task 8: A run usa o eixo e as passagens da pauta

**Files:**
- Modify: `src/forge/executors/preparacao.py` (`CHAVES_DA_MENTE`), `src/forge/domain/execucao.py` (`RunSnapshot`), `src/forge/agents/research.py` (`pesquisar`), `src/forge/executors/pesquisa.py`, `src/forge/orchestration/graph.py` (`build_graph`, `node_plan`), `src/forge/executors/roteiro.py`
- Test: `tests/executors/test_preparacao.py`, `tests/domain/test_execucao.py` (ou o arquivo de testes de `RunSnapshot` existente), `tests/agents/test_research.py`, `tests/orchestration/test_graph.py`, `tests/executors/test_pesquisa.py`, `tests/executors/test_roteiro.py`

**Interfaces:**
- Consumes: a chave `variedade` do snapshot (Task 6).
- Produces:
  - `CHAVES_DA_MENTE = ("mente_canal", "variedade")`.
  - `RunSnapshot.eixo_fixo -> str | None` (`None` sem a chave; `"sem_eixo"` vira `"sem_eixo"`, quem consome decide).
  - `RunSnapshot.passagens_verificadas -> list[Passagem]` (vazia sem a chave; item ilegível pulado).
  - `pesquisar(..., sementes: Sequence[Passagem] = ())`: as sementes entram em `passagens` antes da primeira rodada (já julgadas: não passam pelo juiz de novo); contam para `minimum_sources`; as rodadas de busca seguem como hoje e somam.
  - `build_graph(..., eixo_fixo: str | None = None)`: com `eixo_fixo`, `node_plan` devolve `eixo = None if eixo_fixo == "sem_eixo" else eixo_fixo`, ignorando `plano.eixo`; sem ele, nada muda.
  - `PesquisaExecutor.execute` passa `sementes=context.passagens_verificadas`; `RoteiroExecutor.execute` passa `eixo_fixo=context.eixo_fixo`.

- [ ] **Step 1: Write the failing tests**:
  - `test_preparacao_aceita_snapshot_com_variedade` (o mesmo hash de entrada com e sem a chave).
  - `test_run_snapshot_le_eixo_e_passagens` (e lista vazia/`None` sem a chave).
  - `test_pesquisar_com_sementes_parte_delas` (modelo e acervo falsos de `test_research.py`; com 3 sementes e `minimum_sources=3`, há uma só rodada e as 3 estão no bundle).
  - `test_plano_usa_eixo_fixo` e `test_plano_sem_eixo_fixo_usa_o_do_modelo` (em `test_graph.py`, no padrão dos testes de `node_plan`).
  - `test_sem_eixo_fixo_vira_plano_sem_eixo` (frontmatter do `02-plan` sem linha `eixo:`).
  - `test_pesquisa_passa_sementes` e `test_roteiro_passa_eixo_fixo` (executores com `pesquisar`/`build_graph` substituídos por espiões).
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/executors tests/agents/test_research.py tests/orchestration/test_graph.py tests/domain -q` → os novos FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run to verify they pass** — `uv run pytest -q` (suíte inteira) → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat: run da Mente usa o eixo e as passagens da pauta verificada"`.

---

### Task 9: Prompts dos ciclos e do pedido

**Files:**
- Modify: `src/forge/prompts/mente_canal_ciclo_diario.md`, `mente_canal_ciclo_semanal.md`, `mente_canal_ciclo_manual.md`, `mente_canal_pedido_video.md`
- Test: `tests/services/test_mente_canal.py` (ou o teste que já confere o texto dos prompts carregados)

O que muda no texto (mantendo o resto):
- Antes de escolher tema: chamar `estado_variedade`; não propor eixo, autor ou família listados como travados.
- Ordem de fontes de pauta: o que as lições e a análise do canal sustentam (origem `estudo` ou `analise`); ideia guardada pelo criador no Board (origem `criador`); sem isso, um livro da reserva (origem `reserva_acervo`), formulando a pauta pela dor do espectador a partir dele.
- `verificar_tema` leva `eixo` e, quando já houver, `titulo` e `promessa`; recusa do juiz não gasta verificação, então tente outra pauta de família diferente.
- `gerar_video` leva `origem`.
- Remover as instruções de "não repita tema" que viraram regra de código e qualquer frase que mande tentar contornar recusa.
- Pedido: com tema do criador, origem `criador`; se recusado por rodízio, família ou assunto, a mensagem final diz a regra que travou e o que está livre (de `estado_variedade`), sem gerar outro tema.

- [ ] **Step 1: Write the failing test**: `test_prompts_dos_ciclos_citam_estado_variedade_e_origem` (os quatro prompts carregados por `load_prompt` contêm `estado_variedade`, `origem` e `reserva_acervo`; o do pedido contém `criador`).
- [ ] **Step 2: Run to verify it fails** — `uv run pytest tests/services/test_mente_canal.py -k prompts -v` → FAIL.
- [ ] **Step 3: Edit the prompts.**
- [ ] **Step 4: Run to verify it passes** → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): prompts escolhem tema pela variedade e pela reserva"`.

---

### Task 10: "Por que este vídeo" mostra a variedade

**Files:**
- Modify: `src/forge/services/mente_canal_porque.py`, `web/components/mente-porque.tsx`, tipos do painel onde `porque` é tipado (o mesmo arquivo que tipa `acervo` e `demanda` hoje)
- Test: `tests/services/test_mente_canal_porque.py`, `web/components/mente-porque.test.tsx`

**Interfaces:**
- Produces: `porque_da_execucao` ganha `variedade: {origem, eixo, familia, autores_principais, novidade, motivo} | None` (da chave `variedade` do snapshot; `None` sem ela, sem quebrar runs antigas).
- No painel, dentro do passo "2. Por que este tema": linha "Origem: <rótulo>" (`estudo` = "Estudos", `analise` = "Análise do canal", `reserva_acervo` = "Reserva do acervo", `criador` = "Pedido ou ideia do criador"), "Eixo", "Família de assunto", "Autores principais" e "Novidade: julgada" ou "Novidade não julgada (o juiz falhou)". Sem `variedade`, nada aparece.

- [ ] **Step 1: Write the failing tests**: `test_porque_traz_variedade` e `test_porque_sem_variedade_e_none` (Python); no vitest, `"mostra origem, eixo, família e novidade"` e `"sem variedade não mostra o bloco"`.
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/services/test_mente_canal_porque.py -q` e, em `web/`, `npx vitest run components/mente-porque.test.tsx` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run to verify they pass** — os dois comandos → PASS; `npx tsc --noEmit` em `web/` sem erro.
- [ ] **Step 5: Commit** — `git commit -m "feat(painel): por que este video mostra origem, eixo e familia"`.

---

### Task 11: Documentação e verificação final

**Files:**
- Modify: `CLAUDE.md` (nova subseção na Mente do canal, depois da Fase 4: "Variedade dos longos"), `.env.example` (as sete variáveis com os padrões)
- Test: suíte inteira

- [ ] **Step 1:** Escrever a subseção do `CLAUDE.md`: regra do histórico (o que entra, falha segura o tema 7 dias, catálogo), rodízio com os padrões, juiz antes do acervo e teto próprio, família com rótulo reusado e tabela v22, fallback do juiz, snapshot `variedade` (eixo fixo no `plan`, passagens como sementes da pesquisa, `CHAVES_DA_MENTE`), `estado_variedade` e a reserva, códigos de recusa, e o link para a spec e este plano.
- [ ] **Step 2:** `uv run pytest -q` → todos PASS. Em `web/`: `npx vitest run` e `npx tsc --noEmit` → sem falha.
- [ ] **Step 3: Commit** — `git commit -m "docs: variedade dos longos da Mente"`.

**Fora desta fase (não fazer):** agentes, fila, quadro de indicações, agenda por código. Subir em produção exige o prod parado para a migração v22 e é decisão do criador.
