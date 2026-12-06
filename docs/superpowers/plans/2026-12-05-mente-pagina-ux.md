# Página da Mente: encontrar e entender — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Reorganizar a página da Mente em torno de "Hoje", trocar ids crus por títulos com link e mostrar, para cada vídeo da Mente, a cadeia "Da ideia à tese".

**Architecture:** Um serviço novo de leitura (`services/mente_canal_porque.py`) resolve títulos, referências, o porquê de uma execução e o vídeo recente, só a partir do banco e das pastas das execuções; duas rotas novas e três campos novos em respostas existentes o expõem. No painel, a página `Mente` ganha abas novas, linha de estado, painéis laterais (conversa e porquê) e a aba Hoje; Decisões e Calendário viram uma aba; Experimentos e Histórico mostram títulos.

**Tech Stack:** FastAPI + SQLite (sem migração), pytest; Next.js 16 / React 19 / TypeScript, vitest + Testing Library.

**Spec:** `docs/superpowers/specs/2026-12-05-mente-pagina-ux-design.md`

## Global Constraints

- Nenhuma migração de banco; nenhuma biblioteca nova no painel ou no backend.
- As rotas novas e os campos novos só leem banco e pastas das execuções: nunca chamam YouTube, acervo ou modelo.
- Toda rota nova passa por `exigir_canal(request, canal_id)` antes de qualquer leitura.
- A vista do porquê mostra só o que está gravado; parte sem dado é `null` na API e vira a nota de falta na tela, nunca um resumo inventado. Nota fixa para run sem passo `gerar_video`: "O raciocínio desta escolha não foi gravado."
- Título de uma execução (regra única, uma só função no backend): título do vídeo no `catalogo_canal` do canal quando o `publicacao.json` da run está `concluida` com `video_id` presente no catálogo; senão `pauta_aprovada.titulo` do snapshot, se não vazio; senão `runs.tema`.
- Rótulo da demanda, literal: "sinais relativos, sem volume de busca".
- Texto da Mente continua renderizado por `TextoMente` como elementos React, nunca HTML.
- Abas, nesta ordem e com estes rótulos: Hoje (`hoje`), Decisões e agenda (`decisoes`), Experimentos (`experimentos`), Estudos (`estudos`), Histórico (`historico`). `?aba=` antigo: `visao`→`hoje`, `calendario`→`decisoes` rolando até a Agenda, `log`→`historico`.
- Só um painel lateral aberto por vez (conversa ou porquê); abrir um fecha o outro. Esc e "Fechar" fecham e devolvem o foco a quem abriu.
- Ordem dos achados em Hoje: confiança alta, média, baixa; empate mantém a ordem do modelo; 3 visíveis por padrão.
- Situação do vídeo recente (backend devolve a chave, painel o rótulo): `queued`/`preparing`/`running`/`pausing`/`paused`/`validating`/`interrupted` → `produzindo` "Produzindo"; `completed` sem `publicacao.json` concluído → `pronto` "Pronto"; concluído com `publicar_em` no futuro → `agendado` "Agendado"; concluído sem data futura → `publicado` "Publicado"; `failed` → `falhou` "Falhou"; `cancelled` → `cancelado` "Cancelado".
- Commits terminam com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Nunca `git stash`. Comandos git simples, um por vez (o gancho recusa `cd ... && git`).
- Comandos: backend `uv run pytest <alvo> -q`; painel, de `web/`: `npx vitest run <alvo>`, `npx tsc --noEmit`, `npm run lint`.

## Review Focus

1. Link antigo da Linha do tempo (`?aba=log&sessao=X`, `?aba=calendario`, `?aba=visao`) abre a aba nova certa, com a sessão aberta ou a Agenda à vista — teste em Task 5.
2. Texto da Mente com uma palavra hexadecimal comum ("deadbeef", "cafebabe") ou com prefixo que casa com duas execuções continua texto, sem link — testes em Task 1 (ambíguo) e Task 4 (não resolvido).
3. Execução da Mente com o plano ainda não rodado, sessão sem passo `gerar_video` (ou passo recusado) ou Short derivado: o painel abre e mostra o que há, com as notas de falta — testes em Task 2 e Task 6.
4. `?porque=` de execução do criador ou de outro canal: 404 `run_desconhecida` na API e, no painel, a mensagem "Este vídeo não foi gerado pela Mente." sem quebrar a aba — testes em Task 2 e Task 6.
5. Relatório antigo sem `videos` nos achados, sem recomendações ou sem achados: Hoje não desenha títulos de seção vazios — teste em Task 7.

---

### Task 1: Títulos de execução e referências no texto

**Files:**
- Create: `src/forge/services/mente_canal_porque.py`
- Modify: `src/forge/api/routes/mente_canal.py` (rota nova)
- Test: `tests/services/test_mente_canal_porque.py`, `tests/api/test_mente_canal_porque.py`

**Interfaces:**
- Produces (serviço):
  - `titulos_das_execucoes(db, runs_dir: Path, canal: str, run_ids: Iterable[str]) -> dict[str, str]` — regra de título das Global Constraints; ids de outro canal ou desconhecidos ficam fora do dicionário; `publicacao.json` ilegível (`ValueError`/`OSError` de `ler_estado`) cai para a pauta/tema.
  - `resolver_referencias(db, runs_dir: Path, canal: str, ids: list[str]) -> list[dict]` — cada item `{"id": <como veio>, "tipo": "run"|"video", "id_completo": str, "titulo": str}`. Run: id com 36 caracteres igual ao `runs.id`, ou 8 a 12 hex minúsculos que prefixam **exatamente uma** run do canal (`canal_id = canal`). Vídeo: id de 11 caracteres `[A-Za-z0-9_-]` presente em `catalogo_canal` do canal (título do catálogo). Ambíguo, desconhecido ou de outro canal: omitido. Ordem da saída = ordem de entrada, sem repetição.
  - `MAX_REFERENCIAS = 50`.
- Produces (rota): `GET /api/canais/{canal}/mente/referencias?ids=<id>&ids=<id>` → `{"referencias": [...]}`; mais de 50 ids → 422 `muitas_referencias` (via `_erro`).

- [ ] **Step 1: Write the failing service tests** (fixtures do banco no padrão de `tests/services/test_mente_canal_plano.py`; runs via `ControlPlaneService.enfileirar`, catálogo por `INSERT INTO catalogo_canal`, `publicacao.json` por `gravar_modelo(..., EstadoPublicacao(etapa="concluida", video_id=..., canal_id=...))`)

```python
def test_titulo_prefere_catalogo_depois_pauta_depois_tema(...):
    # run A publicada com video_id "abcdefghijk" no catálogo titulado "Título público"
    # run B sem publicação, snapshot pauta_aprovada.titulo = "Título da pauta"
    # run C sem publicação e sem pauta, tema "tema c"
    assert titulos_das_execucoes(db, runs_dir, "UC1", [a, b, c]) == {
        a: "Título público", b: "Título da pauta", c: "tema c"}

def test_titulo_ignora_run_de_outro_canal(...):
    assert titulos_das_execucoes(db, runs_dir, "UC1", [run_de_uc2]) == {}

def test_referencia_por_prefixo_unico_e_video(...):
    refs = resolver_referencias(db, runs_dir, "UC1", [run_a[:8], "abcdefghijk"])
    assert refs == [
        {"id": run_a[:8], "tipo": "run", "id_completo": run_a, "titulo": "Título público"},
        {"id": "abcdefghijk", "tipo": "video", "id_completo": "abcdefghijk", "titulo": "Título público"}]

def test_prefixo_ambiguo_e_hex_comum_ficam_de_fora(...):
    # duas runs cujo id começa igual (UPDATE runs SET id=... para forçar "aaaaaaaa-...")
    assert resolver_referencias(db, runs_dir, "UC1", ["aaaaaaaa", "deadbeef"]) == []
```

- [ ] **Step 2: Run to verify fail**

Run: `uv run pytest tests/services/test_mente_canal_porque.py -q`
Expected: FAIL (`ModuleNotFoundError: forge.services.mente_canal_porque`)

- [ ] **Step 3: Implement the two functions and `MAX_REFERENCIAS` in `src/forge/services/mente_canal_porque.py`**

Prefixo com `LIKE ? || '%'` e `LIMIT 2` para detectar ambiguidade; `ler_estado` de `services/publicacao.py` para o `publicacao.json`; uma consulta ao catálogo por lote.

- [ ] **Step 4: Write the failing API tests** (padrão de `tests/api/test_mente_canal_plano.py`, `client`/`services`)

```python
def test_referencias_resolve_e_omite(client, services):
    r = client.get(f"{BASE}/referencias", params={"ids": [run_id[:8], "deadbeef"]})
    assert r.status_code == 200
    assert [x["id_completo"] for x in r.json()["referencias"]] == [run_id]

def test_referencias_acima_do_teto_422(client):
    r = client.get(f"{BASE}/referencias", params={"ids": [f"{i:08x}" for i in range(51)]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "muitas_referencias"

def test_referencias_de_canal_sem_acesso_recusa(api_factory, services): ...  # mesmo padrão de test_decisao_de_outro_canal_404
```

- [ ] **Step 5: Implement the route in `src/forge/api/routes/mente_canal.py`** (`ids: list[str] = Query(default=[])`, `exigir_canal` primeiro, `services.settings.studio_runs_dir` como `runs_dir`).

- [ ] **Step 6: Run both test files** — `uv run pytest tests/services/test_mente_canal_porque.py tests/api/test_mente_canal_porque.py -q` → PASS

- [ ] **Step 7: Commit** — `git add` dos quatro arquivos; `git commit -m "feat(mente): titulos de execucao e referencias no texto"`

---

### Task 2: O porquê de uma execução

**Files:**
- Modify: `src/forge/services/mente_canal_porque.py`, `src/forge/api/routes/mente_canal.py`
- Test: os dois arquivos de teste da Task 1

**Interfaces:**
- Consumes: `titulos_das_execucoes` (Task 1); `MenteRepository(db).passos(sessao_id)` (devolve `ordem`, `ferramenta`, `entrada`, `saida`, `estado`); `MARCA_MENTE` de `services/mente_canal_plano.py`. A tese sai do último `02-plan*.md`: expor em `services/artefatos.py` `ler_tese(run_dir: Path) -> tuple[str | None, str | None]` (tese e eixo), reusando `_ultimo(run_dir, "plan")`, `_corpo`, `_parse_blocos` e `ler_eixo`; arquivo ausente ou seção vazia = `(None, None)`.
- Produces:
  - `ROTULO_SINAL: dict[str, str]` — rótulos legíveis das ferramentas de leitura, ao menos: `resumo_canal` "Resumo do canal", `listar_videos` "Vídeos do canal", `detalhe_video` "Detalhe de vídeo", `listar_execucoes` "Execuções", `publicacoes_agendadas` "Publicações agendadas", `listar_decisoes` "Fila de decisões", `calendario` "Calendário", `estado_board` "Board", `listar_fluxos` "Fluxos", `placar_experimentos` "Placar dos experimentos", `analise_fluxos` "Análise por fluxo", `atualizar_placar` "Números do YouTube", `catalogo_acervo` "Catálogo do acervo", `ler_notas` "Notas da Mente", `linha_do_tempo` "Linha do tempo", `listar_referencias` "Referências", `listar_estudos` "Estudos", `ler_comentarios` "Comentários", `pesquisar_demanda` "Demanda", `buscar_videos` "Busca de vídeos", `verificar_tema` "Acervo". Ferramenta fora do mapa: o próprio nome.
  - `porque_da_execucao(db, runs_dir: Path, canal: str, run_id: str) -> dict | None` — `None` se a run não é do canal ou o snapshot não tem `MARCA_MENTE`. Chaves fixas (parte sem dado = `None`): `run_id`, `titulo`, `formato`, `sessao` (`{id, tipo, iniciada_em, pedido}`; `pedido` = texto da primeira mensagem quando `tipo == "pedido_video"`), `pauta` (o `pauta_aprovada` do snapshot sem `aprovacao_id`/`revisao`), `justificativa`, `licoes` (`[{id, texto}]` lidas de `mente_canal_licoes`; ausente na entrada = `[]`), `fluxo` (`{id, nome, versao, estado, metrica_alvo_efetiva}`), `acervo` (`{consultas, sustentado, recebidas, aprovadas, livros: [str], passagens: [{path, trecho}]}`, até 15 passagens com trecho de 300), `demanda` (`{verificacao: <bloco demanda da verificação ou None>, pesquisas: [{termo, sugestoes}]}` ou `None` sem nada), `sinais` (`[str]`, rótulos sem repetição na ordem do primeiro uso), `tese` (`{texto, eixo}` ou `None`), `short` (`{gancho, ideia, trecho, origem_run_id, origem_titulo}` ou `None`).
  - Regras: passo de origem = `gerar_video` com `estado == "ok"` e `saida["run_id"] == run_id` na sessão da marca; verificação = último `verificar_tema` `ok` com `ordem` menor e `entrada["tema"].strip().casefold()` igual ao `pauta["tema"]` normalizado; pesquisas = `pesquisar_demanda` `ok` com `ordem` menor; sinais = passos `ok` com `ordem` menor (sem `gerar_video`, `gravar_nota`, `emitir_relatorio`). Short derivado (`proposta_short` no snapshot): `short` preenchido, `pauta`/`acervo`/`justificativa` `None`, sinais de todos os passos `ok` da sessão até o `aprovar_short`. Livros: distintos pelo prefixo do `path` antes do primeiro `/` (o caminho canônico do acervo começa pelo livro); confirmar o formato em `services/acervo.py` (`PassageOut.path`) e usar o campo de título se a passagem o trouxer.
  - Rota: `GET /api/canais/{canal}/mente/execucoes/{run_id}/porque` → o dicionário; `None` → 404 `run_desconhecida`.

- [ ] **Step 1: Write failing service tests**

```python
def test_porque_monta_a_cadeia_completa(...):
    # sessão com passos: resumo_canal ok, pesquisar_demanda ok, verificar_tema ok (tema igual, caixa diferente),
    # gerar_video ok com saida {"run_id": run}; 02-plan-r1.md com "## Tese\n\nA tese."
    p = porque_da_execucao(db, runs_dir, "UC1", run)
    assert p["justificativa"] == "Porque sim."
    assert p["sinais"] == ["Resumo do canal", "Demanda", "Acervo"]
    assert p["acervo"]["aprovadas"] == 9 and len(p["acervo"]["passagens"]) <= 15
    assert p["demanda"]["pesquisas"][0]["termo"] == "desmarcar compromisso"
    assert p["tese"] == {"texto": "A tese.", "eixo": None}
    assert p["pauta"]["promessa"] == "Mostrar como avisar cedo."

def test_porque_ignora_gerar_video_recusado_e_passos_depois(...):
    # gerar_video recusado antes do ok; verificar_tema depois do ok não conta
    assert p["acervo"]["consultas"] == ["primeira"]

def test_porque_sem_passo_e_sem_plano(...):
    p = porque_da_execucao(...)  # run com marca, sessão sem passos, sem 02-plan
    assert p["justificativa"] is None and p["acervo"] is None and p["tese"] is None
    assert p["pauta"] is not None

def test_porque_do_short_derivado(...):
    assert p["short"]["gancho"] == "G" and p["pauta"] is None

def test_porque_run_do_criador_ou_outro_canal_e_none(...):
    assert porque_da_execucao(db, runs_dir, "UC1", run_sem_marca) is None
    assert porque_da_execucao(db, runs_dir, "UC1", run_de_uc2) is None
```

- [ ] **Step 2: Run to verify fail** — `uv run pytest tests/services/test_mente_canal_porque.py -q` → FAIL (`ImportError: porque_da_execucao`)
- [ ] **Step 3: Implement `ROTULO_SINAL`, `porque_da_execucao` (e `ler_tese` em `artefatos.py` se preciso)**
- [ ] **Step 4: Write failing API tests** — `test_porque_200_traz_pauta` (status 200, `json()["pauta"]["tema"]`) e `test_porque_run_do_criador_404` (`code == "run_desconhecida"`)
- [ ] **Step 5: Implement the route**
- [ ] **Step 6: Run** — `uv run pytest tests/services/test_mente_canal_porque.py tests/api/test_mente_canal_porque.py -q` → PASS
- [ ] **Step 7: Commit** — `feat(mente): rota do porque de cada video`

---

### Task 3: Títulos nas respostas existentes, vídeo recente e prompt do relatório

**Files:**
- Modify: `src/forge/services/mente_canal_porque.py`, `src/forge/api/routes/mente_canal.py` (`_corpo`, `sessoes`), `src/forge/services/mente_canal_experimentos.py` (`placar`), `src/forge/prompts/mente_canal_sistema.md`
- Test: os dois arquivos de teste da Task 1; `tests/services/test_mente_canal_experimentos.py`; teste de prompt novo em `tests/services/test_mente_canal_porque.py`

**Interfaces:**
- Consumes: `titulos_das_execucoes` (Task 1).
- Produces:
  - `video_recente(db, runs_dir: Path, canal: str, agora: datetime) -> dict | None` — run mais recente com `MARCA_MENTE`, formato longo (`formato_da_run` do snapshot), `created_at >= agora - 7 dias`; `{run_id, titulo, criado_em, situacao, fluxo: {id, nome, estado}}`; `situacao` pela tabela das Global Constraints.
  - `videos_das_sessoes(db, runs_dir: Path, canal: str, sessao_ids: list[str]) -> dict[str, list[dict]]` — por sessão, `[{run_id, titulo}]` dos `gerar_video` e `aprovar_short` `ok` (este pela run criada, se a saída trouxer `run_id`; conferir a saída real de `aprovar_short` em `PlanoMente.aprovar_short`).
  - `GET /mente` ganha `video_recente`; `GET /mente/sessoes` ganha `videos` em cada sessão (`[]` sem vídeo); cada run de `versoes[].runs` em `GET /mente/experimentos` ganha `titulo` (`str | None`) e `da_mente` (`bool`, snapshot com `MARCA_MENTE`; fluxos embutidos também são usados pela Mente, então a origem da versão não serve de critério).
  - Prompt: parágrafo novo em `mente_canal_sistema.md`, logo após a regra das escritas permitidas:

    > O relatório é lido pelo criador, não por outro agente. Abra o `resumo` com a conclusão em uma frase. Não cite nomes de ferramentas. Cite um vídeo pelo título e uma execução pelo tema; o id, se ajudar, vem entre parênteses depois. Cada recomendação é uma ação que o criador pode fazer.

- [ ] **Step 1: Write failing tests**

```python
def test_video_recente_situacoes(...):  # parametrize: queued->produzindo, completed sem publicação->pronto,
    # publicação concluida com publicar_em futuro->agendado, sem data->publicado, failed->falhou
    assert video_recente(db, runs_dir, "UC1", agora)["situacao"] == esperado

def test_video_recente_ignora_short_criador_e_antigo(...):
    assert video_recente(db, runs_dir, "UC1", agora) is None

def test_estado_traz_video_recente(client, services): assert "video_recente" in client.get(BASE).json()
def test_sessoes_trazem_videos(client, services): assert client.get(f"{BASE}/sessoes").json()["sessoes"][0]["videos"] == [{"run_id": run, "titulo": "t"}]
def test_placar_runs_trazem_titulo(...): assert versao["runs"][0]["titulo"] == "Título da pauta"
def test_prompt_sistema_pede_relatorio_para_o_criador():
    texto = load_prompt("mente_canal_sistema")
    assert "Não cite nomes de ferramentas" in texto and "conclusão em uma frase" in texto
```

- [ ] **Step 2: Run to verify fail** — `uv run pytest tests/services/test_mente_canal_porque.py tests/api/test_mente_canal_porque.py tests/services/test_mente_canal_experimentos.py -q` → FAIL
- [ ] **Step 3: Implement** (títulos em lote: um `titulos_das_execucoes` por resposta, nunca por linha)
- [ ] **Step 4: Run the same command plus `uv run pytest tests/api/test_mente_canal.py tests/api/test_mente_canal_plano.py tests/api/test_mente_canal_experimentos.py -q`** → PASS
- [ ] **Step 5: Commit** — `feat(mente): video recente, titulos nas sessoes e experimentos, relatorio para o criador`

---

### Task 4: Tipos, fontes e referências no painel

**Files:**
- Create: `web/lib/mente-porque.ts`, `web/components/use-referencias.ts`
- Modify: `web/components/texto-mente.tsx`, `web/lib/mente.ts` (`EstadoMente.video_recente?`, `SessaoResumo.videos?`), `web/lib/mente-experimentos.ts` (`RunVersao.titulo?: string | null`, `RunVersao.da_mente?: boolean`)
- Test: `web/lib/mente-porque.test.ts`, `web/components/texto-mente.test.tsx`, `web/components/use-referencias.test.tsx`

**Interfaces:**
- Produces:
  - `type Referencia = { id: string; tipo: "run" | "video"; id_completo: string; titulo: string }`
  - `interface PorqueVideo` — espelho exato do dicionário da Task 2; `interface VideoRecente` — espelho da Task 3, com `situacao: "produzindo" | "pronto" | "agendado" | "publicado" | "falhou" | "cancelado"`.
  - `const ROTULO_SITUACAO: Record<VideoRecente["situacao"], string>` (rótulos das Global Constraints).
  - `idsCandidatos(texto: string): string[]` — sem repetição, na ordem: UUID `[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}`; hex `\b[0-9a-f]{8,12}\b` que não seja parte de UUID; id de vídeo `(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{11}(?![A-Za-z0-9_-])` que tenha ao menos um dígito ou maiúscula (evita palavras comuns de 11 letras).
  - `hrefReferencia(canal: string, r: Referencia): string` — run: `urlRunPlano(canal, r.id_completo)`; vídeo: `/canais/${encodeURIComponent(canal)}/videos/${encodeURIComponent(r.id_completo)}`.
  - `fontesPorque = { referencias(canal, ids: string[]): Promise<{referencias: Referencia[]}>, porque(canal, runId): Promise<PorqueVideo> }` (via `studioRequest`/`urlMente`; `ids` vazio não faz pedido e devolve `{referencias: []}`).
  - `useReferencias(canal: string, textos: string[], fontes = fontesPorque): Map<string, Referencia>` — um pedido por conjunto de candidatos (até 50, os primeiros), chave = `id` como veio; falha devolve mapa vazio sem aviso.
  - `TextoMente` aceita `referencias?: Map<string, Referencia>` e `canal?: string`; com os dois, cada ocorrência de id resolvido vira `<a href={hrefReferencia(...)} title={id}>{titulo}</a>`; ids não resolvidos e texto sem as props ficam como hoje.

- [ ] **Step 1: Write failing tests**

```ts
it("idsCandidatos acha uuid, prefixo e vídeo sem repetir", () => {
  expect(idsCandidatos("run 9eca060c e 9eca060c, vídeo XS4pdO4hBlc, uuid 9eca060c-7017-40b4-9d1a-253c4f496c3c"))
    .toEqual(["9eca060c-7017-40b4-9d1a-253c4f496c3c", "9eca060c", "XS4pdO4hBlc"]);
});
it("idsCandidatos ignora palavra comum de 11 letras", () => { expect(idsCandidatos("comentarios")).toEqual([]); });
it("TextoMente troca id resolvido por link com título e deixa o resto", () => {
  render(<TextoMente canal="UC1" texto="Veja run 9eca060c e deadbeef." referencias={new Map([["9eca060c",
    { id: "9eca060c", tipo: "run", id_completo: "9eca060c-7017-40b4-9d1a-253c4f496c3c", titulo: "Convite" }]])}/>);
  expect(screen.getByRole("link", { name: "Convite" })).toHaveAttribute("title", "9eca060c");
  expect(screen.getByText(/deadbeef/)).toBeInTheDocument();
});
it("useReferencias com falha devolve mapa vazio", async () => { /* fonte que rejeita; mapa.size === 0 */ });
```

- [ ] **Step 2: Run to verify fail** — `npx vitest run lib/mente-porque.test.ts components/texto-mente.test.tsx components/use-referencias.test.tsx` → FAIL
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run tests + `npx tsc --noEmit`** → PASS
- [ ] **Step 5: Commit** — `feat(painel): referencias da Mente viram titulos com link`

---

### Task 5: Esqueleto da página: abas, URL, cabeçalho, linha de estado e painéis laterais

**Files:**
- Create: `web/lib/mente-abas.ts`, `web/components/mente-linha-estado.tsx`
- Modify: `web/components/mente.tsx`, `web/components/mente-conversa.tsx`, `web/app/globals.css`
- Test: `web/lib/mente-abas.test.ts`, `web/components/mente.test.tsx`, `web/components/mente-conversa.test.tsx`

**Interfaces:**
- Consumes: `EstadoMente` (Task 4).
- Produces:
  - `type AbaMente = "hoje" | "decisoes" | "experimentos" | "estudos" | "historico"`; `ABAS: { id: AbaMente; rotulo: string }[]` na ordem das Global Constraints.
  - `lerUrlMente(busca: string): { aba: AbaMente | null; sessao: string | null; agenda: boolean; porque: string | null }`.
  - `MenteLinhaEstado({ estado }: { estado: EstadoMente })` — selo Ativa/Pausada/Desligada (modelo no `title`), próximo ciclo, custo de hoje como medidor (`<meter>` com rótulo "US$ 0,94 de US$ 5,00"), vídeo do dia (`uso.meta_dia > 0`), longos, Shorts e publicações na semana; sem `uso_semana`, só os três primeiros.
  - `Mente` mantém `fontes` injetável e passa a guardar: `aba`, `painel: { tipo: "conversa" } | { tipo: "porque"; runId: string } | null`, `rascunho: { texto: string; n: number } | null`; expõe às abas `onPorque(runId: string, origem: HTMLElement | null)` e `onPerguntar(texto: string)`. Na montagem, `lerUrlMente(window.location.search)` define a aba (nula = Hoje), abre a sessão do Histórico, rola até `#mente-agenda` quando `agenda` e abre o painel do porquê quando `porque` (sem quem devolver o foco: ao fechar, o foco vai para a aba ativa). A abertura do painel do porquê renderiza `MentePorque` (Task 6) — nesta task, um marcador `<aside aria-label="Por que este vídeo">` com o botão Fechar basta; a Task 6 o substitui.
  - Cabeçalho: ação primária "Perguntar à Mente" (`btn-primary`; só com a Mente ativa; Desligada mantém "Ativar" como primária); secundárias "Pedir vídeo", "Rodar ciclo agora", "Pausar mente"/"Retomar". Abaixo de 720 px, "Rodar ciclo agora" e "Pausar/Retomar" vão para um `<details className="mente-mais">` com `<summary>Mais</summary>` (CSS decide a visibilidade; os dois conjuntos existem no DOM com `hidden` por media query — testes procuram pelo nome dentro de `getAllByRole`).
  - `MenteConversa` ganha a prop `rascunho?: { texto: string; n: number } | null`: cada `n` novo escreve o texto na caixa e põe o foco nela, sem enviar.

- [ ] **Step 1: Write failing tests**

```ts
it.each([
  ["?aba=visao", { aba: "hoje", sessao: null, agenda: false, porque: null }],
  ["?aba=log&sessao=s9", { aba: "historico", sessao: "s9", agenda: false, porque: null }],
  ["?aba=calendario", { aba: "decisoes", sessao: null, agenda: true, porque: null }],
  ["?aba=experimentos&porque=r1", { aba: "experimentos", sessao: null, agenda: false, porque: "r1" }],
  ["?aba=xyz", { aba: null, sessao: null, agenda: false, porque: null }],
])("lerUrlMente %s", (busca, esperado) => expect(lerUrlMente(busca)).toEqual(esperado));

it("abas novas na ordem e setas percorrem", ...);            // nomes: Hoje, Decisões e agenda, Experimentos, Estudos, Histórico
it("linha de estado mostra custo e vídeo do dia", ...);       // "US$ 0,42 de US$ 5,00", "Vídeo do dia 1 de 1"
it("abrir o porquê fecha a conversa e Esc devolve o foco", ...);
it("onPerguntar abre a conversa com o texto escrito sem enviar", ...); // fontes.perguntar não chamado
```
Atualizar os testes de `mente.test.tsx` que procuram "Visão geral"/"Log" para os nomes novos.

- [ ] **Step 2: Run to verify fail** — `npx vitest run lib/mente-abas.test.ts components/mente.test.tsx components/mente-conversa.test.tsx` → FAIL
- [ ] **Step 3: Implement** (aba Hoje, nesta task, ainda renderiza `MenteVisaoGeral`; Decisões e agenda renderiza `MenteDecisoes` seguido de `MenteCalendario`; Histórico renderiza `MenteLog`)
- [ ] **Step 4: Run tests, `npx tsc --noEmit`, `npm run lint`** → PASS
- [ ] **Step 5: Commit** — `feat(painel): abas novas, linha de estado e paineis laterais da Mente`

---

### Task 6: Painel "Da ideia à tese"

**Files:**
- Create: `web/components/mente-porque.tsx`
- Modify: `web/components/mente.tsx` (troca o marcador da Task 5), `web/app/globals.css`
- Test: `web/components/mente-porque.test.tsx`

**Interfaces:**
- Consumes: `fontesPorque`, `PorqueVideo`, `useReferencias`, `TextoMente` (Task 4); `onAbrirSessao(id)` de `Mente`.
- Produces: `MentePorque({ canal, runId, fontes = fontesPorque, onFechar, onAbrirSessao }: {...})` — `<aside role="dialog" aria-modal="false" aria-labelledby>` com título "Por que este vídeo" e o título do vídeo; foco no título ao montar; Esc chama `onFechar`.
  - Passos, nesta ordem e com estes títulos: "1. O que a Mente leu" (etiquetas de `sinais`; `sessao.pedido` em destaque "Seu pedido: …"), "2. Por que este tema" (`justificativa` com referências, lições, fluxo com estado e métrica-alvo), "3. O acervo sustenta?" ("N de M passagens aprovadas, K livros", livros, `<details><summary>Ver passagens</summary>`; demanda com o rótulo "sinais relativos, sem volume de busca"), "4. A pauta" (pergunta, recorte, promessa com a legenda "a tese que a Mente propôs", blocos numerados), "5. A tese do roteiro" (texto com a legenda "a tese que o roteirista escreveu a partir da pauta e da pesquisa"; `null` → "O plano ainda não rodou.").
  - `justificativa` e `acervo` nulos (sem Short) → no lugar dos passos 2 e 3, "O raciocínio desta escolha não foi gravado."
  - Short: passos "1. O que a Mente leu", "2. A proposta de Short" (gancho, ideia, trecho, link do longo de origem pelo título), "3. A tese do roteiro".
  - Rodapé: "Abrir execução" (`urlRunPlano`) e "Ver a sessão no Histórico" (chama `onAbrirSessao(sessao.id)`; some sem sessão).
  - 404 → "Este vídeo não foi gerado pela Mente."; outro erro → mensagem e "Tentar novamente".

- [ ] **Step 1: Write failing tests** — completo (5 títulos de passo, "9 de 40 passagens aprovadas, 4 livros", rótulo da demanda, legenda da promessa, link "Abrir execução"); sem passo (nota de raciocínio, passos 4 e 5 presentes); plano não rodado ("O plano ainda não rodou."); Short ("2. A proposta de Short"); 404 (mensagem); Esc chama `onFechar`.
- [ ] **Step 2: Run to verify fail** — `npx vitest run components/mente-porque.test.tsx` → FAIL
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run, `npx tsc --noEmit`** → PASS
- [ ] **Step 5: Commit** — `feat(painel): painel Da ideia a tese da Mente`

---

### Task 7: Aba Hoje

**Files:**
- Create: `web/components/mente-hoje.tsx`, `web/components/mente-decisao-cartao.tsx`
- Modify: `web/components/mente-decisoes.tsx` (usa o cartão extraído), `web/components/mente.tsx`, `web/app/globals.css`
- Delete: `web/components/mente-visao-geral.tsx`, `web/components/mente-visao-plano.tsx`, `web/components/mente-visao-plano.test.tsx` (casos ainda válidos migram para `mente-hoje.test.tsx`)
- Test: `web/components/mente-hoje.test.tsx`, `web/components/mente-decisoes.test.tsx`

**Interfaces:**
- Consumes: `useReferencias`, `TextoMente`, `ROTULO_SITUACAO` (Task 4); `onPorque`, `onPerguntar`, `onAbrirSessao`, `recarregar` de `Mente` (Task 5); `fontesPlano`, `fontesExperimentos`; `GraficoBarrasOrdenadas` de `@/components/graficos`.
- Produces:
  - `CartaoDecisao({ canal, d, ocupado, erro, onResolver, onPorque? })` exportado de `mente-decisao-cartao.tsx` (mesmo comportamento de hoje; ganha "Por que este vídeo" quando `d.run_id` e `d.tipo !== "promocao"`); `mente-decisoes.tsx` o importa.
  - `MenteHoje({ canal, estado, ultimaSessao, onAbrirSessao, onAbrirDecisoes, onPorque, onPerguntar, onMudou })`, nesta ordem:
    1. "Precisa de você" — só com `decisoes_pendentes > 0` ou aviso de conexão (a lógica de `ERRO_CONEXAO` de `mente-visao-geral.tsx` vem junto); até 3 `CartaoDecisao` pendentes de `fontesPlano.decisoes(canal, "pendente")`; "Ver todas (N)" chama `onAbrirDecisoes`.
    2. "Vídeo de hoje" — de `estado.video_recente`; título "Vídeo de hoje" quando `criado_em` é do dia local, senão "Vídeo mais recente" com a data; fluxo com estado, `ROTULO_SITUACAO`, link "Abrir execução", botão "Por que este vídeo".
    3. "Último relatório" — data e tipo; `resumo` com classe que corta em 3 linhas e botão "Ler tudo"/"Mostrar menos"; "Achados" (só se houver) em lista: título, selo de confiança, `n=`, vídeos (`videos ?? []`) como títulos via referências, `<details><summary>Ver evidência</summary>`, botão "Perguntar sobre isto" (`onPerguntar(achado.titulo)`); ordem por confiança e 3 visíveis com "Ver os N achados"; "Próximos passos" (só se houver) com `TextoMente` + referências; "Como a Mente chegou a isto" (`onAbrirSessao(sessao_id)`). Sem relatório: "A Mente ainda não emitiu relatório."
    4. "Próximos 7 dias" — de `fontesPlano.calendario`; vazio: uma linha "Nenhuma publicação agendada."
    5. "Placar dos fluxos" — `GraficoBarrasOrdenadas` por formato (longo e Short em gráficos separados), um item por versão `atual` com razão D+7 não nula (`rotulo` = nome do fluxo, `valor` = razão, `detalhe` = `n=` e confiança, `unidade` "× a mediana", `limite` = número de itens); sem item: "Ainda sem vídeos com D+7 lido."; link "Ver em Experimentos".
  - Falha de calendário, decisões ou experimentos esconde só a própria seção.

- [ ] **Step 1: Write failing tests** — sem pendência não há "Precisa de você"; com 5 pendentes mostra 3 cartões e "Ver todas (5)"; ordem dos achados (alta antes de baixa); relatório antigo sem `videos`, sem recomendações e sem achados não mostra "Achados" nem "Próximos passos"; "Perguntar sobre isto" chama `onPerguntar` com o título; "Por que este vídeo" chama `onPorque(run_id, ...)`; placar com dois formatos desenha dois gráficos.
- [ ] **Step 2: Run to verify fail** — `npx vitest run components/mente-hoje.test.tsx components/mente-decisoes.test.tsx` → FAIL
- [ ] **Step 3: Implement** e ligar `MenteHoje` na aba Hoje em `mente.tsx`
- [ ] **Step 4: Run `npx vitest run components/mente`, `npx tsc --noEmit`, `npm run lint`** → PASS
- [ ] **Step 5: Commit** — `feat(painel): aba Hoje da Mente`

---

### Task 8: Decisões e agenda, Experimentos, Histórico e Estudos

**Files:**
- Modify: `web/components/mente-decisoes.tsx`, `web/components/mente-calendario.tsx`, `web/components/mente-experimentos.tsx`, `web/components/mente-log.tsx`, `web/components/mente-estudos.tsx` (só o formulário de referência), `web/components/mente.tsx`, `web/app/globals.css`
- Test: `mente-decisoes.test.tsx`, `mente-calendario.test.tsx`, `mente-experimentos.test.tsx`, `mente-log.test.tsx`, `mente-estudos.test.tsx`

**Interfaces:**
- Consumes: `CartaoDecisao` (Task 7); `onPorque` (Task 5); `RunVersao.titulo`, `SessaoResumo.videos` (Task 4).
- Produces:
  - Decisões e agenda: `MenteDecisoes({ canal, onMudou, onPorque })` com seções "Pendentes", "Agenda" (o `MenteCalendario({ canal, onPorque })` dentro, com `id="mente-agenda"`; `agenda: true` da URL rola até ele) e "Resolvidas" num `<details>` fechado com `<summary>Resolvidas (N)</summary>`. Item de vídeo da agenda tem "Por que este vídeo" quando é da Mente: agendado com `origem === "mente"`; em produção e prontos sempre (o calendário só os lista para runs da Mente). Ids de execução não aparecem como texto visível em nenhum cartão.
  - Experimentos: execuções de cada versão num `<details>` com `<summary>Ver N execuções</summary>`; cada linha mostra `titulo ?? "Execução sem título"`, formato, estado em palavras e data, com links "Execução", "Vídeo" (se `video_id`) e "Por que este vídeo" (só com `da_mente`). Nenhum UUID visível. O placar por formato ganha a razão D+7 como barra horizontal simples (CSS, largura proporcional a `min(razao, 3) / 3`) ao lado do texto atual.
  - Histórico: cada linha da lista de sessões mostra o tipo em selo e, com `videos.length > 0`, os títulos (o primeiro e "+N").
  - Estudos: o campo "Canal do YouTube" usa a classe de campo do painel (`input`) com rótulo visível acima e o botão alinhado; nenhuma outra mudança.

- [ ] **Step 1: Write failing tests** — resolvidas começam fechadas com contagem; agenda tem `id="mente-agenda"`; nenhum texto visível casa `/[0-9a-f]{8}-[0-9a-f]{4}/` nos cartões de Decisões e nas execuções de Experimentos; "Ver 17 execuções" abre a lista com títulos; Histórico mostra o título do vídeo da sessão; Estudos tem `getByLabelText("Canal do YouTube (link, @handle ou ID)")` com a classe `input`.
- [ ] **Step 2: Run to verify fail** — `npx vitest run components/mente` → FAIL nos casos novos
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run `npx vitest run`, `npx tsc --noEmit`, `npm run lint`** → PASS (suíte inteira do painel)
- [ ] **Step 5: Commit** — `feat(painel): decisoes e agenda, execucoes por titulo e historico com videos`

---

### Task 9: Documentação e aceite no navegador

**Files:**
- Modify: `CLAUDE.md` (seção "Mente do canal, Fase 1", item **Painel**: abas novas, linha de estado, painéis laterais, Hoje, referências e o porquê, com as duas rotas novas e os campos novos), `docs/superpowers/plans/2026-12-05-mente-pagina-ux.md` (registro de execução ao fim)

- [ ] **Step 1: Backend inteiro** — `uv run pytest -q`; esperado: só as falhas já conhecidas e sem relação (`test_get_publication_expoe_short_e_checklist`) e as instáveis da suíte inteira.
- [ ] **Step 2: Painel inteiro** — de `web/`: `npx vitest run`, `npx tsc --noEmit`, `npm run lint` → PASS
- [ ] **Step 3: Aceite visual** na cópia do banco já em uso (`dev-teste/dados`, API 8775, painel 3110, sem worker, `FORGE_MENTE_CANAL_AGENDADOR=false`; reiniciar API e painel para pegar o código novo): capturas em 1440 px e 390 px de Hoje, do painel do porquê do vídeo `9eca060c-7017-40b4-9d1a-253c4f496c3c`, de Decisões e agenda, Experimentos e Histórico; abrir `?aba=log&sessao=<id>` e `?aba=calendario` antigos; conferir sem rolagem horizontal em 390 px e foco devolvido ao fechar os painéis.
- [ ] **Step 4: Update CLAUDE.md and the plan record; commit** — `docs: pagina da Mente reorganizada e o porque de cada video`

## Registro da execução

Commits de `7d919e1` a HEAD, por tarefa:

- T1 `e713ef9` títulos de execução e referências no texto (regra única de título, resolver de ids).
- T2 `42d0fde` rota do porquê de cada vídeo (`porque_da_execucao`).
- T3 `8ea3f8f` vídeo recente, títulos nas sessões e experimentos, relatório escrito para o criador.
- T4 `6c35ac1` referências da Mente viram títulos com link (`TextoMente`, `useReferencias`).
- T5 `84c4006` abas novas, linha de estado e painéis laterais.
- T6 `265f3b3`, `62cdb17` painel "Da ideia à tese" e demanda legível.
- T7 `3a595e2`, `3a595e2..8710240` aba Hoje, com correção do "Ver todas" e da falha visível.
- T8 `3075916`, `e93c889` Decisões e agenda, execuções por título, histórico com vídeos, data nas execuções de Experimentos.
- Onda de correções da revisão final: `d3237d3` (rota de títulos), `d32068d` (rótulos de sinal, título único no calendário, guarda do vídeo recente), `8d5d699` (painel: rolagem lateral, foco, evidências, acabamentos) e o commit de documentação.

Decisões (ledger `progress.md`):

- Rota do resolver de títulos renomeada para `GET /mente/titulos?ids=`; o tipo TS passou a `ReferenciaTexto`. A rota `/mente/referencias` do resolver sombreava a lista de canais de referência do Estudos.
- Situação nova `agendamento_cancelado` ("Agendamento cancelado") antes do fallback "publicado".
- "Perguntar sobre isto" fica escondido com a Mente desligada, porque o backend recusa a conversa.
- Abas consomem `useAcoesMente()` em vez de props `onPorque`/`onPerguntar`.
- Demanda normalizada no backend (`termo`, `total_sugestoes`, `interrogativas`, `mediana_views`, `videos_concorrentes`), só estado `ok`.
- "Pausada" mantém "Retomar" como ação primária; falha ao ler decisões com pendência mantém "Precisa de você" com aviso.
- 422 `muitas_referencias` por `JSONResponse` direto, com a forma de corpo dos outros erros.

O que resta: falhas conhecidas e sem relação com a página, `test_get_publication_expoe_short_e_checklist` (data fixa vencida) e o cancelamento em `test_subprocesso` (instável só na suíte inteira). Minors deixados de propósito: M7, M10 e os "fine to leave" da revisão final.

