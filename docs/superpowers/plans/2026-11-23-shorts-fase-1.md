# Shorts — Fase 1: perfil de formato e Short do zero

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Uma run do Studio com `formato: "short"` produz, do tema ao MP4 1080×1920 publicável, um Short de 45–60 s com roteiro curto, imagens 9:16 e legenda queimada, sem mudar nada no que uma run longa produz.

**Architecture:** Um `PerfilFormato` imutável concentra tudo o que muda por formato: arquitetura narrativa, limites, dimensões, prompts e acabamento. A run carrega `formato` no `config_snapshot` e `RunSnapshot.perfil` o resolve. Agentes, gates e executores recebem o perfil com default `PERFIL_LONGO`, e nenhum código testa `formato` solto.

**Tech Stack:** Python 3.12, Pydantic v2, LangGraph, ffmpeg/ASS, pytest; Next.js + Vitest no painel.

**Spec:** `docs/superpowers/specs/2026-11-23-shorts-design.md`

## Fases

Este plano é a Fase 1. As outras duas dependem das interfaces daqui e ganham plano próprio quando esta fase estiver em `main`:

- **Fase 2 — Propostas e Short derivado:**
  - geração das 5 propostas (BackgroundTask com slot `llm`) e validação por código;
  - persistência de lotes e propostas, com vínculo proposta → run e aprovação idempotente;
  - lote desatualizado quando o roteiro do longo muda;
  - vínculo Short → longo consultável;
  - pesquisa do derivado copiando passagens, sem chamar o acervo;
  - herança do `fluxo_geracao` do longo;
  - referência ao longo só no Fecho;
  - seção "Shorts" na página da run longa.
- **Fase 3 — Publicação do derivado:**
  - bloqueio sem `video_id` do longo e link manual do longo;
  - regra de data (o Short nunca vai ao ar antes do longo);
  - sugestão de agenda espaçada;
  - link do longo na descrição;
  - checklist do "vídeo relacionado".

## Global Constraints

- Run sem `formato` no snapshot é `"longo"`. Toda run existente continua idêntica: `uv run pytest` passa sem mudar nenhuma expectativa de teste existente.
- Nenhum executor, agente ou gate testa `formato == "short"`. Eles leem campos do `PerfilFormato`. Única exceção: código que só tem o artefato em mãos (`conferir_embalagem`, `publicacao.py`) decide pelo `Embalagem.formato`, que é dado gravado no artefato.
- Short: seções `Gancho` (12–30 palavras), `Nucleo` (70–110), `Fecho` (20–35). Total fora de 100–175 palavras é bloqueante.
- Short: vídeo 1080×1920 e imagem 576×1024. É a mesma contagem de pixels de 1024×576, que já cabe na VRAM da RX 580.
- Short: sem thumbnail, sem capítulos, sem comentário fixado, sem cartão de tela cheia e sem envio de `.srt` ao YouTube. A legenda é queimada.
- Short do zero não menciona vídeo longo em nenhuma seção. Achado bloqueante `referencia_longo`.
- Logs com `structlog`, em pares chave=valor. Nomes de domínio em português.
- Escopo da CLI: `forge roteiro` continua só longo. O Short do zero entra pelo Studio.

## Review Focus

1. **Run antiga sem `formato`, ou com formato desconhecido.** Sem o campo, a run é longa. Valor desconhecido falha com `ValueError` claro, nunca vira longo em silêncio. Teste na Task 1.
2. **Modelo escreve `Núcleo` com acento.** `perfil.canonizar("Núcleo") == "Nucleo"`, senão o gate acusa seção ausente. Teste na Task 1.
3. **Retomada (`attempt > 1`) de run short.** `_resume_content` lê o rascunho com os nomes do perfil curto em vez de descartá-lo por não ter as nove seções. Teste na Task 4.
4. **Cache de imagem compartilhado entre formatos.** O mesmo prompt e a mesma seed nos dois formatos geram chaves de cache diferentes. Uma imagem 16:9 em cache nunca serve um Short. Teste na Task 7.
5. **Short com um único clipe.** A montagem e o crossfade funcionam com 1 imagem, sem junção. Teste na Task 8.

---

### Task 1: Perfil de formato

**Files:**
- Create: `src/forge/domain/formato.py`
- Modify: `src/forge/domain/roteiro.py` (adicionar `ARQUITETURA_SHORT`; `canonizar_nome` aceita arquitetura)
- Modify: `src/forge/domain/execucao.py` (`RunSnapshot.perfil`)
- Test: `tests/domain/test_formato.py`

**Interfaces:**
- Produces:
  - `Formato = Literal["longo", "short"]`
  - `class PerfilFormato(BaseModel)`, frozen, com os campos:
    - `formato: Formato`
    - `arquitetura: tuple[NarrativeSection, ...]`
    - `palavras_minimo: int`, `palavras_maximo: int | None`, `palavras_aviso: int | None`
    - `video_largura: int`, `video_altura: int`
    - `imagem_largura: int`, `imagem_altura: int`
    - `midia_alvo_segundos: int | None` (`None` usa `settings.midia_alvo_segundos`)
    - `prompt_plan: str`, `prompt_write: str`, `prompt_review: str`, `prompt_beats: str`, `prompt_embalagem: str`
    - `thumbnail: bool`, `capitulos: bool`, `comentario_fixado: bool`
    - `cartoes_tela_cheia: bool`, `legenda_queimada: bool`, `enviar_srt: bool`
    - `proibe_referencia_longo: bool`
    - `duracao_maxima_segundos: float | None`, `duracao_aviso_segundos: float | None`
  - `PerfilFormato.nomes -> list[str]` (property)
  - `PerfilFormato.canonizar(nome: str) -> str`
  - `PerfilFormato.aplicar(settings: Settings) -> Settings`: cópia com `image_width`, `image_height` e, quando não `None`, `midia_alvo_segundos`.
  - `PERFIL_LONGO`, `PERFIL_SHORT`, `perfil_de(formato: Formato) -> PerfilFormato`, `formato_da_run(config_snapshot: Mapping[str, Any]) -> Formato`
  - `ARQUITETURA_SHORT: tuple[NarrativeSection, ...]` em `domain/roteiro.py`
  - `canonizar_nome(nome: str, arquitetura: Sequence[NarrativeSection] = ARQUITETURA) -> str`
  - `RunSnapshot.perfil -> PerfilFormato` (property)

Valores:
- `PERFIL_LONGO` reproduz o de hoje:
  - `ARQUITETURA`; `palavras_minimo=1500`, `palavras_maximo=None`, `palavras_aviso=2800`;
  - vídeo 1920×1080; imagem 1024×576; `midia_alvo_segundos=None`;
  - prompts `plan`, `write_secao`, `review`, `beats`, `embalagem`;
  - todas as flags de acabamento `True` e `proibe_referencia_longo=False`;
  - durações `None`.
- `PERFIL_SHORT`:
  - `ARQUITETURA_SHORT`; `palavras_minimo=100`, `palavras_maximo=175`, `palavras_aviso=None`;
  - vídeo 1080×1920; imagem 576×1024; `midia_alvo_segundos=7`;
  - prompts `plan_short`, `write_short_secao`, `review_short`, `beats_short`, `embalagem_short`;
  - `legenda_queimada=True`, `proibe_referencia_longo=True` e as demais flags de acabamento `False`;
  - `duracao_maxima_segundos=180`, `duracao_aviso_segundos=75`.
- `ARQUITETURA_SHORT`, com `instrucao` curta em português conforme a tabela da spec, seção 5:
  - `Gancho`, alvo (12, 30), `abre_loop=True`;
  - `Nucleo`, alvo (70, 110);
  - `Fecho`, alvo (20, 35), `fecha_loop=True`.

- [ ] **Step 1: Write the failing tests**

```python
def test_run_sem_formato_e_longa():
    assert formato_da_run({}) == "longo"
    assert perfil_de(formato_da_run({"preset": "local-recomendado-v1"})) is PERFIL_LONGO

def test_formato_desconhecido_falha():
    with pytest.raises(ValueError, match="formato"):
        formato_da_run({"formato": "reels"})

def test_perfil_longo_reproduz_constantes_atuais():
    assert PERFIL_LONGO.nomes == SECOES_NOMES
    assert (PERFIL_LONGO.video_largura, PERFIL_LONGO.video_altura) == (1920, 1080)
    assert (PERFIL_LONGO.imagem_largura, PERFIL_LONGO.imagem_altura) == (1024, 576)
    assert PERFIL_LONGO.palavras_minimo == 1500

def test_perfil_short():
    assert PERFIL_SHORT.nomes == ["Gancho", "Nucleo", "Fecho"]
    assert (PERFIL_SHORT.video_largura, PERFIL_SHORT.video_altura) == (1080, 1920)
    assert PERFIL_SHORT.imagem_largura * PERFIL_SHORT.imagem_altura == 1024 * 576
    assert sum(s.alvo_palavras[0] for s in ARQUITETURA_SHORT) >= PERFIL_SHORT.palavras_minimo
    assert sum(s.alvo_palavras[1] for s in ARQUITETURA_SHORT) <= PERFIL_SHORT.palavras_maximo

def test_canonizar_acento_no_short():
    assert PERFIL_SHORT.canonizar("Núcleo") == "Nucleo"
    assert canonizar_nome("Tensão") == "Tensao"  # longo inalterado

def test_aplicar_troca_dimensoes_sem_mutar():
    base = Settings()
    curto = PERFIL_SHORT.aplicar(base)
    assert (curto.image_width, curto.image_height) == (576, 1024)
    assert curto.midia_alvo_segundos == 7
    assert (base.image_width, base.image_height) == (1024, 576)

def test_run_snapshot_resolve_perfil(run_snapshot_factory):
    assert run_snapshot_factory(config_snapshot={"formato": "short"}).perfil is PERFIL_SHORT
```

Use a fábrica de `RunSnapshot` que já existe em `tests/` (em `tests/domain/test_execucao.py`). Se ela não existir, monte o objeto direto nesse teste.

- [ ] **Step 2: Run** `uv run pytest tests/domain/test_formato.py -v`. Expected: FAIL (`ModuleNotFoundError: forge.domain.formato`).
- [ ] **Step 3: Implement** os itens de Interfaces. Quando `canonizar_nome` recebe a arquitetura padrão, usa o `_POR_CHAVE` já existente; com outra arquitetura, monta o mapa na hora.
- [ ] **Step 4: Run** `uv run pytest tests/domain -v` e depois `uv run pytest -q`. Expected: tudo PASS.
- [ ] **Step 5: Commit** `feat(formato): perfil de formato longo/short`

---

### Task 2: Gate do roteiro por perfil

**Files:**
- Modify: `src/forge/services/qualidade_roteiro.py`
- Test: `tests/services/test_qualidade_roteiro.py`

**Interfaces:**
- Consumes: `PerfilFormato`, `PERFIL_LONGO`, `PERFIL_SHORT` (Task 1)
- Produces:
  - `avaliar_roteiro(roteiro, passages_by_section=None, *, perfil: PerfilFormato = PERFIL_LONGO, permite_referencia_longo_no_fecho: bool = False) -> ScriptGateReport`
  - `conferir_roteiro(..., *, perfil=PERFIL_LONGO, permite_referencia_longo_no_fecho=False)`, com os mesmos kwargs.
  - Código de achado novo: `referencia_longo`, grave. A Fase 2 passa `permite_referencia_longo_no_fecho=True` no derivado.

Comportamento:
- A seção esperada e os alvos saem de `perfil.arquitetura`, não de `ARQUITETURA`.
- O total abaixo de `perfil.palavras_minimo` é grave. Acima de `perfil.palavras_maximo`, quando o campo não é `None`, é grave com o código `palavras_total_acima`. `palavras_aviso` continua como aviso.
- O regex `_REFERENCIA_LONGO` casa com: "vídeo completo", "vídeo longo", "no canal tem um vídeo", "assista ao vídeo", "link na descrição". Ele só roda quando `perfil.proibe_referencia_longo` é verdadeiro. Com `permite_referencia_longo_no_fecho=True`, a seção `Fecho` fica fora da checagem.
- O código de achado do total abaixo do mínimo não muda, para não quebrar testes do longo.

- [ ] **Step 1: Write the failing tests**

```python
def test_short_valido_aprova(roteiro_short_valido):   # 3 seções, ~140 palavras, passagens ancoradas
    assert conferir_roteiro(roteiro_short_valido, perfil=PERFIL_SHORT).approved

def test_short_acima_de_175_reprova(roteiro_short_valido):
    report = conferir_roteiro(_inflar(roteiro_short_valido, 200), perfil=PERFIL_SHORT)
    assert "palavras_total_acima" in report.codes

def test_short_com_nove_secoes_reprova_por_secao_inesperada(roteiro_longo_valido):
    assert not conferir_roteiro(roteiro_longo_valido, perfil=PERFIL_SHORT).approved

def test_short_do_zero_nao_cita_video_longo(roteiro_short_valido):
    report = conferir_roteiro(_com_fecho(roteiro_short_valido, "O raciocínio completo está no vídeo completo."), perfil=PERFIL_SHORT)
    assert "referencia_longo" in report.codes

def test_derivado_aceita_referencia_so_no_fecho(roteiro_short_valido):
    fecho = _com_fecho(roteiro_short_valido, "O raciocínio inteiro está no vídeo completo do canal.")
    assert conferir_roteiro(fecho, perfil=PERFIL_SHORT, permite_referencia_longo_no_fecho=True).approved
    gancho = _com_gancho(roteiro_short_valido, "Assista ao vídeo completo antes.")
    assert "referencia_longo" in conferir_roteiro(gancho, perfil=PERFIL_SHORT, permite_referencia_longo_no_fecho=True).codes

def test_gancho_short_com_saudacao_reprova(roteiro_short_valido):
    report = conferir_roteiro(_com_gancho(roteiro_short_valido, "Olá, pessoal! Hoje vamos..."), perfil=PERFIL_SHORT)
    assert not report.approved
```

Fixtures `roteiro_short_valido` e helpers (`_inflar`, `_com_fecho`, `_com_gancho`) vão no próprio arquivo de teste, no padrão das fixtures do longo que já existem ali.

- [ ] **Step 2: Run** `uv run pytest tests/services/test_qualidade_roteiro.py -v`. Expected: os novos FAIL (`unexpected keyword argument 'perfil'`).
- [ ] **Step 3: Implement** a assinatura acima e substitua `ARQUITETURA` e `PALAVRAS_TOTAL_MINIMO` pelo perfil nos três pontos de uso: linhas ~166, ~267 e ~291.
- [ ] **Step 4: Run** `uv run pytest tests/services/test_qualidade_roteiro.py -v && uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(qualidade): gate do roteiro por perfil de formato`

---

### Task 3: Agentes e grafo recebem o perfil

**Files:**
- Modify:
  - `src/forge/agents/plan.py`, `src/forge/agents/write.py`, `src/forge/agents/review.py`
  - `src/forge/orchestration/graph.py`
- Create:
  - `src/forge/prompts/plan_short.md`
  - `src/forge/prompts/write_short_secao.md`
  - `src/forge/prompts/review_short.md`
- Test:
  - `tests/agents/test_write.py`, `tests/agents/test_plan.py`, `tests/agents/test_review.py`
  - `tests/orchestration/test_graph.py` (ou o arquivo de grafo existente em `tests/orchestration/`)
  - `tests/agents/test_prompts.py`

**Interfaces:**
- Consumes: `PerfilFormato` (Task 1)
- Produces:
  - `planejar(model, tema, research, *, run_dir=None, diretrizes="", perfil: PerfilFormato = PERFIL_LONGO) -> Plano`
  - `escrever(..., diretrizes="", perfil: PerfilFormato = PERFIL_LONGO) -> tuple[Roteiro, str | None]`
  - `revisar(model, roteiro, *, ..., diretrizes="", perfil: PerfilFormato = PERFIL_LONGO) -> ReviewResult`
  - `build_graph(model, settings, inicio="tema", revisor=None, *, ..., perfil: PerfilFormato = PERFIL_LONGO)`. Repassa o perfil para `planejar`, `escrever` e `revisar`.

Comportamento:
- `escrever` itera `perfil.arquitetura` e usa `perfil.prompt_write`. `_plano_de_revisao` compara com `perfil.nomes`. `_validar_secao` não muda.
- `planejar` e `revisar` carregam `perfil.prompt_plan` e `perfil.prompt_review`. `Nota.secao` é canonizada com `perfil.canonizar`.
- Os três prompts curtos recebem exatamente os mesmos placeholders dos longos correspondentes. `load_prompt(...).format(...)` não pode falhar por placeholder faltando.
- O conteúdo dos prompts segue a spec:
  - **`plan_short.md`:** uma ideia só, as três partes, tese de uma frase.
  - **`write_short_secao.md`:** Short de 45–60 s, voz de `skills/canal.md`, uma citação no máximo e nenhuma menção a vídeo longo.
  - **`review_short.md`:** os critérios do `review.md` (afirmação sem passagem, citação literal, tradução anunciada) e mais três: se sustenta sem o longo, entrega uma ideia só, o gancho cumpre o que promete. Notas só podem apontar `Gancho`, `Nucleo` ou `Fecho`.
- `test_prompts.py` já confere placeholders dos prompts. Estenda-o para os três prompts novos.

- [ ] **Step 1: Write the failing tests**

```python
def test_escrever_short_faz_tres_chamadas(fake_model_secoes):
    roteiro, _ = escrever(fake_model_secoes, "tema", "tese", "esboco", "notas", [], perfil=PERFIL_SHORT)
    assert [s.nome for s in roteiro.secoes] == ["Gancho", "Nucleo", "Fecho"]
    assert fake_model_secoes.chamadas == 3
    assert "write_short_secao" in fake_model_secoes.prompts_usados  # ou: conteúdo distintivo do prompt curto

def test_revisao_short_reescreve_so_secao_apontada(fake_model_secoes, roteiro_short_valido):
    notas = [Nota(dimensao="ritmo", problema="x", secao="Núcleo")]
    roteiro, _ = escrever(fake_model_secoes, ..., notas, anterior=roteiro_short_valido, perfil=PERFIL_SHORT)
    assert fake_model_secoes.chamadas == 1

def test_build_graph_repassa_perfil(monkeypatch):
    # espiona escrever/planejar/revisar e confere perfil=PERFIL_SHORT nas três

def test_prompts_curtos_tem_placeholders_dos_longos():
    for curto, longo in [("plan_short", "plan"), ("write_short_secao", "write_secao"), ("review_short", "review")]:
        assert _placeholders(curto) == _placeholders(longo)
```

Use os fakes de modelo que já existem em `tests/agents/test_write.py`, em vez de criar novos.

- [ ] **Step 2: Run** `uv run pytest tests/agents tests/orchestration -v`. Expected: os novos FAIL.
- [ ] **Step 3: Implement** os kwargs e os três prompts.
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(roteiro): agentes e grafo seguem o perfil de formato`

---

### Task 4: Executores de pesquisa e roteiro usam o perfil

**Files:**
- Modify: `src/forge/executors/roteiro.py`
- Test: `tests/executors/test_roteiro.py`

**Interfaces:**
- Consumes: `RunSnapshot.perfil` (Task 1), `build_graph(..., perfil=)` (Task 3), `conferir_roteiro(..., perfil=)` (Task 2)

Comportamento:
- `ScriptExecutor.execute` passa `perfil=context.perfil` para `build_graph`.
- `_resume_content` faz o parse com `set(context.perfil.nomes)` e compara com esse conjunto. Para isso passa a receber o `context`, que já recebe.
- `validate` chama `conferir_roteiro(..., perfil=context.perfil)`.
- `prepare` já inclui `config_snapshot` no hash. Nada a mudar ali.
- `ResearchExecutor` não muda nesta fase: o Short do zero pesquisa igual ao longo.

- [ ] **Step 1: Write the failing tests**

```python
def test_run_short_gera_roteiro_de_tres_secoes(script_executor_fake, snapshot_short):
    result = script_executor_fake.run(snapshot_short, emit)
    assert result.gate.approved
    assert [s.nome for s in script_executor_fake._roteiro.secoes] == ["Gancho", "Nucleo", "Fecho"]

def test_retomada_de_short_reaproveita_rascunho(tmp_run_short_com_rascunho):
    ctx = tmp_run_short_com_rascunho(attempt=2)
    assert ScriptExecutor._resume_content(ctx, bundle)["roteiro"].secoes[1].nome == "Nucleo"

def test_run_longa_inalterada(...):  # o teste de execução longa existente já cobre; não duplicar
```

- [ ] **Step 2: Run** `uv run pytest tests/executors/test_roteiro.py -v`. Expected: os novos FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(studio): etapa de roteiro produz roteiro curto em run short`

---

### Task 5: Embalagem do Short

**Files:**
- Modify:
  - `src/forge/domain/embalagem.py`
  - `src/forge/agents/embalagem.py`
  - `src/forge/services/qualidade_embalagem.py`
- Create: `src/forge/prompts/embalagem_short.md`
- Test: `tests/agents/test_embalagem.py`, `tests/services/test_qualidade_embalagem.py`

**Interfaces:**
- Consumes: `PerfilFormato` (Task 1)
- Produces:
  - `Embalagem.formato: Literal["longo", "short"] = "longo"`
  - `Embalagem.thumbnail: ThumbnailProposta | None = None`, com um `model_validator` que exige thumbnail quando `formato == "longo"`. Embalagens antigas continuam carregando.
  - `class EmbalagemShortProposta(BaseModel)`: `titulos: list[TituloProposto]`, `abertura: str`, `resumo: str = ""`, `tags: list[str]`, `hashtags: list[str]`
  - `embalar(model, roteiro, citacoes, *, aviso_ia, run_dir=None, diretrizes_editoriais="", perfil: PerfilFormato = PERFIL_LONGO) -> Embalagem`
  - `conferir_embalagem(embalagem)`. Ramifica pelo `embalagem.formato`, que é dado do artefato e não teste de perfil no executor:
    - short: sem achados de thumbnail, capítulos ou comentário fixado;
    - os limites de título, descrição e tags do YouTube continuam valendo.

Comportamento:
- Com `perfil.thumbnail`, `perfil.capitulos` e `perfil.comentario_fixado` falsos, `embalar` usa `perfil.prompt_embalagem` e `EmbalagemShortProposta`. Monta `Embalagem(formato=perfil.formato, thumbnail=None, capitulos=[], comentario_fixado="")`.
- A descrição continua montada por código: abertura, fontes de `citacoes` e aviso de IA.
- A nova tentativa com os achados funciona igual nos dois formatos.

- [ ] **Step 1: Write the failing tests**

```python
def test_embalagem_short_sem_thumbnail_nem_capitulos(fake_model_embalagem_short, roteiro_short_valido):
    emb = embalar(fake_model_embalagem_short, roteiro_short_valido, citacoes, aviso_ia=True, perfil=PERFIL_SHORT)
    assert emb.formato == "short" and emb.thumbnail is None
    assert emb.capitulos == [] and emb.comentario_fixado == ""
    assert conferir_embalagem(emb).approved

def test_embalagem_longa_exige_thumbnail():
    with pytest.raises(ValidationError):
        Embalagem(descricao="x", titulos=[...])  # formato longo, sem thumbnail

def test_embalagem_json_antiga_carrega(embalagem_json_legada):
    assert Embalagem.model_validate_json(embalagem_json_legada).formato == "longo"
```

- [ ] **Step 2: Run** `uv run pytest tests/agents/test_embalagem.py tests/services/test_qualidade_embalagem.py -v`. Expected: os novos FAIL.
- [ ] **Step 3: Implement.** Onde o código do longo lê `embalagem.thumbnail.<campo>` (`executors/imagens.py`, `executors/abertura.py`), mantenha o acesso: o validator garante a thumbnail no longo. A Task 7 trata o ramo do Short.
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(embalagem): embalagem de Short sem thumbnail nem capítulos`

---

### Task 6: Plano de mídia vertical

**Files:**
- Modify: `src/forge/agents/midia.py`, `src/forge/executors/plano_midia.py`
- Create: `src/forge/prompts/beats_short.md`
- Test: `tests/agents/test_midia.py`, `tests/executors/test_plano_midia.py`

**Interfaces:**
- Consumes: `RunSnapshot.perfil`, `PerfilFormato.aplicar` (Task 1), `embalar(..., perfil=)` (Task 5)
- Produces:
  - `planejar_midia(model, roteiro, *, alvo_segundos=15, run_dir=None, direcao_editorial="", prompt_beats: str = "beats") -> PlanoMidia`
  - `propor_beats(..., prompt_beats: str = "beats")`

Comportamento:
- `MediaPlanExecutor` passa a usar `settings = context.perfil.aplicar(self.settings)` para tudo dentro da execução. Isso resolve `midia_alvo_segundos=7` no Short.
- `_load_roteiro` faz o parse com `context.perfil.nomes`.
- `_planejar` repassa `perfil` a `embalar` e `prompt_beats=perfil.prompt_beats` a `planejar_midia`.
- `beats_short.md` tem os mesmos placeholders de `beats.md` e pede:
  - vertical 9:16;
  - sujeito no terço central;
  - terço inferior livre para a legenda.
- Checkpoint `previa_abertura`: depende de `revisao_editorial`, que a API recusa em run short (Task 12). Por isso nunca dispara no Short, e o executor não precisa de ramo novo.

- [ ] **Step 1: Write the failing tests**

```python
def test_plano_short_usa_prompt_vertical_e_alvo_7s(fake_model_beats, roteiro_short_valido):
    plano = planejar_midia(fake_model_beats, roteiro_short_valido, alvo_segundos=7, prompt_beats="beats_short")
    assert "9:16" in fake_model_beats.ultimo_prompt
    assert 5 <= len(plano.beats) <= 8   # ~140 palavras / 2,5 palavras/s / 7 s

def test_executor_plano_midia_em_run_short(media_executor_fake, snapshot_short_com_roteiro):
    result = media_executor_fake.run(snapshot_short_com_roteiro, emit)
    assert result.gate.approved
    assert carregar_modelo(run_dir / "video" / "embalagem.json", Embalagem).formato == "short"

def test_prompt_beats_short_tem_placeholders_do_longo(): ...
```

- [ ] **Step 2: Run** os dois arquivos. Expected: os novos FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(midia): plano de mídia vertical para Short`

---

### Task 7: Imagens 9:16

**Files:**
- Modify:
  - `src/forge/executors/estilo_visual.py`
  - `src/forge/executors/imagens.py`
  - `src/forge/executors/codex_images.py`, `src/forge/executors/codex_native_images.py`
- Test:
  - `tests/executors/test_imagens.py`
  - `tests/executors/test_codex_images.py`
  - `tests/executors/test_estilo_visual.py`

**Interfaces:**
- Consumes: `RunSnapshot.perfil`, `PerfilFormato.aplicar` (Task 1)
- Produces: `preset_visual(perfil: PerfilFormato, base: CosmosInteriorPreset = COSMOS_INTERIOR) -> CosmosInteriorPreset`. Usa `dataclasses.replace` com `width=perfil.imagem_largura` e `height=perfil.imagem_altura`.

Comportamento:
- `ImageExecutor` monta seu cliente de imagem com `context.perfil.aplicar(self.settings)` e o preset `preset_visual(context.perfil)`. Hoje o cliente é criado no `__init__`. Se for preciso, passe a criá-lo de forma preguiçosa no `prepare`/`execute`, a partir do contexto.
- O prompt do Codex deixa de fixar "landscape". A orientação sai das dimensões: `"vertical"` quando a altura é maior que a largura, `"landscape"` no outro caso.
- Com `perfil.thumbnail` falso, a etapa não gera thumbnail nem registra o aviso `thumbnail_ausente`. A parte `thumbnail|...` também fica fora do hash.
- O gate de resolução compara com as dimensões do perfil.

- [ ] **Step 1: Write the failing tests**

```python
def test_cache_key_difere_entre_formatos(comfy_client):
    longo = comfy_client.cache_key("p", 42, preset_visual(PERFIL_LONGO), [])
    curto = comfy_client.cache_key("p", 42, preset_visual(PERFIL_SHORT), [])
    assert longo != curto

def test_codex_cache_key_difere_entre_formatos():
    a = CodexImageClient(PERFIL_LONGO.aplicar(Settings())).cache_key("p", 42)
    b = CodexImageClient(PERFIL_SHORT.aplicar(Settings())).cache_key("p", 42)
    assert a != b

def test_prompt_codex_vertical_em_short(): assert "vertical" in prompt_gerado and "landscape" not in prompt_gerado

def test_run_short_gera_576x1024_sem_thumbnail(image_executor_fake, snapshot_short_com_plano):
    result = image_executor_fake.run(snapshot_short_com_plano, emit)
    assert result.gate.approved
    assert all(Image.open(p).size == (576, 1024) for p in imagens_geradas)
    assert not (run_dir / "video" / "thumbnail.jpg").exists()
    assert "thumbnail_ausente" not in {f.code for f in result.gate.findings}
```

Ajuste os nomes das classes de cliente aos reais em `codex_images.py`.

- [ ] **Step 2: Run** os três arquivos. Expected: os novos FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(imagens): imagens 9:16 em run short`

---

### Task 8: Montagem vertical

**Files:**
- Modify:
  - `src/forge/executors/ffmpeg.py`
  - `src/forge/executors/montagem.py`
  - `src/forge/services/cartoes.py`
- Test:
  - `tests/executors/test_ffmpeg.py`
  - `tests/executors/test_montagem.py`
  - `tests/services/test_cartoes.py`

**Interfaces:**
- Consumes: `RunSnapshot.perfil` (Task 1)
- Produces:
  - `build_ken_burns_filter(seconds, index, portrait=False, *, fade=..., fade_in=None, fade_out=None, largura: int = LARGURA, altura: int = ALTURA) -> str`
  - `clip_from_image(..., largura: int = LARGURA, altura: int = ALTURA)`
  - `crossfade_videos(clipes, duracoes, saida, *, crossfade, legendas_ass: Path | Sequence[Path] | None = None, largura: int = LARGURA, altura: int = ALTURA, runner=run_ffmpeg) -> None`. Com vários `.ass`, encadeia um filtro `subtitles=` por arquivo, na ordem dada.
  - `planejar_cartoes(blocos, tempos, citacoes, *, so_rodape: bool = False) -> list[Cartao]`

Comportamento:
- Overscan antes do zoompan:
  - quando `largura >= altura`, `FONTE_LARGA × FONTE_LARGA*9//16`, como hoje;
  - no outro caso, `FONTE_LARGA*9//16 × FONTE_LARGA`.
- `ComposeExecutor` lê `context.perfil`:
  - repassa as dimensões a todas as chamadas ffmpeg e a `gerar_ass`;
  - planeja cartões com `so_rodape=not perfil.cartoes_tela_cheia`;
  - com `perfil.capitulos` falso, não chama `aplicar_tempos_reais` nem emite `capitulos_estimados`; ainda regrava `embalagem.json`, para a trilha (`musica`) aparecer;
  - o gate de resolução compara com `perfil.video_largura × video_altura`.
- Chamadas que hoje não passam as dimensões produzem exatamente a mesma string de filtro que antes. Teste de regressão: snapshot da string do longo.

- [ ] **Step 1: Write the failing tests**

```python
def test_ken_burns_longo_inalterado():
    assert build_ken_burns_filter(5.0, 0) == FILTRO_LONGO_ATUAL   # string capturada antes da mudança

def test_ken_burns_vertical():
    f = build_ken_burns_filter(5.0, 0, largura=1080, altura=1920)
    assert "s=1080x1920" in f and f"scale={FONTE_LARGA * 9 // 16}:{FONTE_LARGA}" in f

def test_crossfade_um_clipe_vertical(fake_runner):
    crossfade_videos([clipe], [5.0], saida, crossfade=0.6, largura=1080, altura=1920, runner=fake_runner)
    assert "xfade" not in fake_runner.filtro and "1080:1920" in fake_runner.filtro

def test_crossfade_dois_ass_encadeados(fake_runner):
    crossfade_videos([a, b], [5.0, 5.0], saida, crossfade=0.6, legendas_ass=[cartoes, legenda], runner=fake_runner)
    assert fake_runner.filtro.index("cartoes") < fake_runner.filtro.index("legenda")

def test_cartoes_so_rodape_descarta_tela_cheia(): ...

def test_montagem_short_sai_1080x1920_sem_capitulos(compose_executor_fake, snapshot_short_pronto_para_montar):
    result = compose_executor_fake.run(snapshot_short_pronto_para_montar, emit)
    assert result.gate.approved
    assert "capitulos_estimados" not in {f.code for f in result.gate.findings}
```

Capture `FILTRO_LONGO_ATUAL` rodando a função **antes** de editá-la e cole o valor no teste.

- [ ] **Step 2: Run** os três arquivos. Expected: os novos FAIL (o teste de regressão do longo passa).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(montagem): montagem vertical 1080x1920`

---

### Task 9: Legenda queimada estilo Shorts

**Files:**
- Create: `src/forge/services/legenda_short.py`
- Modify: `src/forge/executors/montagem.py`
- Test: `tests/services/test_legenda_short.py`, `tests/executors/test_montagem.py`

**Interfaces:**
- Consumes: `Deixa`, `_falado` de `services/legendas.py`; `TrechoTempo` de `services/linha_tempo.py`; `crossfade_videos(legendas_ass=[...])` (Task 8)
- Produces:
  - `agrupar_palavras(texto: str, inicio: float, fim: float, *, maximo: int = 3) -> list[Deixa]`: grupos de 1–3 palavras com o tempo repartido por caracteres no intervalo do bloco, como `legendas._deixas_do_bloco`. Os grupos são contíguos e cobrem `[inicio, fim]` sem lacuna nem sobreposição.
  - `gerar_ass_short(deixas: list[Deixa], *, fonte: Path | str, largura: int, altura: int) -> str`: um estilo `Short`, branco, negrito, contorno preto 6, sem caixa, `Alignment=2`, `MarginV = round(altura * 0.28)` (fora da faixa que a interface do YouTube cobre), tamanho de fonte `round(altura * 0.045)`.

Comportamento:
- Com `perfil.legenda_queimada`, `ComposeExecutor`:
  - gera as deixas a partir dos blocos narrados e dos tempos da `linha_tempo`;
  - grava `video/legenda-short.ass`;
  - passa `[cartoes_ass, legenda_ass]` para `crossfade_videos`, deixando de fora o que for `None`.
- A legenda `.srt` por frase continua sendo gerada e conferida (é o gate que hoje reprova a montagem). Só não é enviada (Task 11).
- Falha ao gerar o `.ass` do Short reprova a montagem com `legenda_short_falhou`, como a legenda `.srt`. É a única legenda do vídeo.

- [ ] **Step 1: Write the failing tests**

```python
def test_agrupa_ate_tres_palavras_cobrindo_o_bloco():
    d = agrupar_palavras("Você relê a mesma mensagem pela quinta vez", 10.0, 13.0)
    assert all(1 <= len(x.texto.split()) <= 3 for x in d)
    assert d[0].inicio == 10.0 and d[-1].fim == 13.0
    assert all(a.fim == b.inicio for a, b in zip(d, d[1:]))

def test_ass_short_posicao_e_escape():
    ass = gerar_ass_short([Deixa(inicio=0, fim=1, texto="{chave}")], fonte="Inter", largura=1080, altura=1920)
    assert "1080" in ass and ",2," in ass and str(round(1920 * 0.28)) in ass
    assert "{chave}" not in ass   # marcação ASS escapada

def test_montagem_short_queima_legenda(compose_executor_fake, snapshot_short_pronto_para_montar, fake_runner):
    compose_executor_fake.run(snapshot_short_pronto_para_montar, emit)
    assert "legenda-short.ass" in fake_runner.filtro
```

- [ ] **Step 2: Run** `uv run pytest tests/services/test_legenda_short.py tests/executors/test_montagem.py -v`. Expected: os novos FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(legenda): legenda queimada estilo Shorts`

---

### Task 10: Validação final por perfil

**Files:**
- Modify: `src/forge/executors/validacao.py`
- Test: `tests/executors/test_validacao.py`

**Interfaces:**
- Consumes: `RunSnapshot.perfil` (Task 1)

Comportamento:
- As resoluções de imagem (hoje `1024x576` fixo, ~linha 240) e de vídeo (hoje `1920x1080`, ~linha 287) vêm de `perfil.imagem_*` e `perfil.video_*`. As mensagens citam o esperado real.
- Com `perfil.duracao_maxima_segundos`, duração acima do limite gera achado grave `video_duration_too_long`. Acima de `duracao_aviso_segundos` gera aviso `video_duration_long`. Valores: 180 s (limite do YouTube para Short) e 75 s.

- [ ] **Step 1: Write the failing tests**

```python
def test_short_1080x1920_aprova(validation_fake, snapshot_short_montado): assert ...approved
def test_short_com_200s_reprova(...): assert "video_duration_too_long" in codes
def test_short_com_80s_avisa_mas_aprova(...): assert approved and "video_duration_long" in codes_de_aviso
def test_longo_1080x1920_reprova(...): assert "video_resolution_invalid" in codes
```

- [ ] **Step 2: Run** `uv run pytest tests/executors/test_validacao.py -v`. Expected: os novos FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(validacao): validação final por perfil de formato`

---

### Task 11: Publicação do Short do zero

**Files:**
- Modify: `src/forge/services/publicacao.py`
- Test: `tests/services/test_publicacao.py`

**Interfaces:**
- Consumes: `Embalagem.formato` (Task 5)

Comportamento:
- Com `embalagem.formato == "short"`, `_publicar` marca `thumbnail` e `legenda` como `"ok"` sem chamar `definir_thumbnail` nem `enviar_legenda`. A legenda já está queimada e o envio do `.srt` duplicaria o texto no CC.
- O upload, o modo privado/agendado e a retomada não mudam.
- `montar_metadados` não muda: o YouTube classifica o Short pelo vídeo vertical de até 3 min.

- [ ] **Step 1: Write the failing tests**

```python
def test_short_nao_envia_thumbnail_nem_srt(run_short_validada, cliente_fake):
    publicar(run_short_validada, cliente=cliente_fake, settings=s, titulo=None, publicar_em=None)
    assert cliente_fake.thumbnails == [] and cliente_fake.legendas == []
    assert ler_estado(run_short_validada).etapa == "concluida"

def test_retomada_de_short_nao_sobe_segundo_video(...): ...   # mesma garantia do longo
```

- [ ] **Step 2: Run** `uv run pytest tests/services/test_publicacao.py -v`. Expected: os novos FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(publicacao): Short sobe sem thumbnail nem legenda separada`

---

### Task 12: Criar Short pelo Studio e vê-lo no painel

**Files:**
- Modify:
  - `src/forge/api/contracts.py`, `src/forge/api/routes/runs.py`
  - `web/components/new-video-form.tsx`
  - `web/components/queue.tsx`, `web/components/history.tsx`
  - `web/components/artifact-preview.tsx` (ou onde o MP4 final é exibido)
  - tipos compartilhados do web (onde `CreateVideoRequest` e `Run` são tipados)
- Test:
  - `tests/api/test_runs.py` (ou o arquivo de rotas de runs existente em `tests/api/`)
  - `web/components/new-video-form.test.tsx`, `web/components/dashboard.test.tsx`

**Interfaces:**
- Consumes: `Formato`, `formato_da_run` (Task 1)
- Produces:
  - `CreateVideoRequest.formato: Formato = "longo"`.
  - `create_video` grava `snapshot["formato"]` só quando `"short"`, para não mudar o hash de runs longas.
  - Combinações recusadas com 422:
    - `formato == "short"` e `revisao_editorial`: nesta fase não há recorte editorial para Short;
    - `formato == "short"` e `referencias_editoriais`.

Comportamento:
- O formulário ganha um controle **Longo / Short**, que começa em Longo.
  - Com Short, esconde revisão editorial e referências e mantém tema, tese, prioridade e fluxo de geração.
  - Envia `formato: "short"` só quando é Short.
- Fila e histórico mostram a marca "Short" quando `run.config_snapshot.formato === "short"`.
- A prévia do MP4 de uma run short usa proporção 9:16, com altura limitada à da área de prévia e sem esticar.

- [ ] **Step 1: Write the failing tests**

```python
def test_criar_short_grava_formato(client):
    r = client.post("/runs", json={"tema": "t", "formato": "short"})
    assert r.status_code == 201 and get_run(r).config_snapshot["formato"] == "short"

def test_criar_longo_nao_grava_formato(client):
    assert "formato" not in get_run(client.post("/runs", json={"tema": "t"})).config_snapshot

def test_short_com_revisao_editorial_recusa(client):
    assert client.post("/runs", json={"tema": "t", "formato": "short", "revisao_editorial": True}).status_code == 422
```

```tsx
it("envia formato short e esconde revisão editorial", async () => { /* seleciona Short, confere payload e ausência do checkbox */ });
it("não envia formato no longo", async () => { /* payload sem chave formato */ });
it("marca runs short na fila", () => { /* render com config_snapshot.formato = "short" → texto "Short" */ });
```

Ajuste a rota (`/runs` ou `/api/runs`) à que `create_video` realmente usa.

- [ ] **Step 2: Run** `uv run pytest tests/api -v` e `cd web && npx vitest run new-video-form dashboard`. Expected: os novos FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q` e `cd web && npm test`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(studio): criar Short do zero pelo painel`

---

### Task 13: Aceite ponta a ponta e documentação

**Files:**
- Modify: `CLAUDE.md` (seção nova "Shorts", curta, no tom das demais)
- Test: `tests/services/test_executors_acceptance.py`

Comportamento:
- Teste de aceite com modelo, acervo, TTS e imagem falsos (o mesmo padrão do aceite longo nesse arquivo). Uma run com `{"formato": "short"}` percorre as oito etapas e termina `completed` com:
  - roteiro de três seções;
  - `embalagem.json` com `formato == "short"`;
  - imagens 576×1024;
  - `video.mp4` 1080×1920 pelo probe falso;
  - `video/legenda-short.ass`;
  - sem `thumbnail.jpg`.
- Seção em `CLAUDE.md`: o perfil de formato e a regra "nenhum executor testa formato"; o que o Short não tem; que a Fase 2 adiciona o derivado.

- [ ] **Step 1: Write the failing test** `test_run_short_ponta_a_ponta`, com as asserções acima.
- [ ] **Step 2: Run** `uv run pytest tests/services/test_executors_acceptance.py -v`. Expected: PASS se as Tasks 1–12 estão certas. Se falhar, o defeito está numa delas: corrija lá, não no teste.
- [ ] **Step 3: Atualize** `CLAUDE.md`.
- [ ] **Step 4: Run** `uv run pytest -q` e `cd web && npm test`. Expected: PASS.
- [ ] **Step 5: Commit** `test(shorts): aceite ponta a ponta do Short do zero`
