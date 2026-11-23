# Shorts — Fase 3: publicação do Short derivado

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Um Short derivado sobe pelo caminho de publicação que já existe e nunca vai ao ar antes do vídeo longo. Ele leva o link do longo na descrição e mostra ao criador o passo manual do vídeo relacionado.

**Architecture:**
- A run derivada grava `video/origem.json` na pesquisa: de qual run veio e o tema dela.
- `services/origem_short.py` resolve o longo: pelo `video/publicacao.json` da run de origem ou por um link manual em `video/longo-manual.json`.
- Antes do upload, uma consulta `videos.list` (`part=snippet,status`) confere a situação real do longo e aplica a regra de data.
- `montar_metadados` acrescenta a linha do vídeo completo à descrição.
- O GET de publicação passa a expor o longo, a data sugerida e o checklist. O painel usa isso na aba Publicação.

**Tech Stack:** Python 3.12, httpx (cliente YouTube próprio), FastAPI, Next.js + Vitest.

**Spec:** `docs/superpowers/specs/2026-11-23-shorts-design.md` (seção 8)

**Depende de:** Fases 1 e 2, já no branch.

## Global Constraints

- O Short derivado só publica quando o `video_id` do longo é conhecido: pela publicação do longo pelo forge ou pelo link informado. Sem ele: `PublicacaoRecusada("Publique o vídeo longo antes, ou informe o link dele")`.
- Regra de data, com a situação real do longo vinda da API no momento do pedido:
  - `privacyStatus == "public"`: o Short pode ser privado ou agendado para qualquer data;
  - `privacyStatus == "private"` com `publishAt`: o Short precisa de `publicar_em >= publishAt`; sem data, ou com data anterior, é recusado;
  - `private` sem `publishAt`, ou `unlisted`: o Short só sobe privado e sem data.
- A descrição do Short derivado ganha, no fim, a linha `Vídeo completo: {titulo_do_longo} — https://youtu.be/{video_id}`. O título vem da API.
- Short do zero e vídeo longo publicam exatamente como hoje. As regras acima valem só quando `video/origem.json` existe.
- Nada é enviado ao YouTube sem um pedido do criador. Os testes nunca tocam a rede.
- Logs com `structlog`, em pares chave=valor. Textos de interface em português.

## Review Focus

1. **Link manual em qualquer formato.** São aceitos `https://youtu.be/ID`, `https://www.youtube.com/watch?v=ID&t=1`, `https://www.youtube.com/shorts/ID`, `https://studio.youtube.com/video/ID/edit` e o ID puro de 11 caracteres. Texto que não tem um ID vira 422 com mensagem clara. Teste na Task 1.
2. **Longo publicado à mão e também pelo forge.** O `publicacao.json` da origem vence o link manual. Teste na Task 1.
3. **API do YouTube fora do ar na conferência.** A publicação não sobe às cegas: falha com o erro do cliente gravado no estado, e um novo pedido é possível. Teste na Task 3.
4. **Retomada de um Short que já subiu.** A conferência da ordem não roda de novo nem bloqueia a retomada do upload, porque o vídeo já existe. Teste na Task 3.
5. **Sugestão de data com irmãos já agendados.** A data sugerida fica a 2 dias do último entre o longo e os irmãos, nunca no mesmo dia de outro. Teste na Task 4.

---

### Task 0: Polling dos Shorts produzidos termina

Resíduo da revisão final da Fase 2.

**Files:**
- Modify: `web/components/shorts-run.tsx`
- Test: `web/components/shorts-run.test.tsx`

Comportamento:
- `ESTADOS_FINAIS` passa a incluir `interrupted`. `paused` também deixa de ser consultado em ciclo: ele espera uma ação do criador, e a tela recarrega quando a seção é aberta de novo.
- Um Short cujo `getRunStatus` falha fica marcado como `desconhecido` e sai do polling depois de 3 falhas seguidas.
- O polling termina quando nenhum Short está em andamento e nenhum lote está `gerando`.
- A resposta que chega depois do unmount ou da troca de `runId` não altera o estado. Use uma flag de montagem ou um `AbortController`, no padrão dos outros componentes.

- [ ] **Step 1: Write the failing tests**:
  - o fetch falha sempre: o polling para depois de 3 tentativas;
  - Short em `paused` ou `interrupted`: sem polling;
  - unmount no meio de um fetch: nenhum `setState`, nenhum aviso.
- [ ] **Step 2: Run** `cd web && npx vitest run shorts-run`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `cd web && npm test && npx tsc --noEmit`. Expected: PASS.
- [ ] **Step 5: Commit** `fix(studio): polling dos Shorts produzidos termina`

---

### Task 1: Origem e vínculo com o longo

**Files:**
- Create: `src/forge/services/origem_short.py`
- Modify: `src/forge/executors/pesquisa.py`, que grava `video/origem.json` no ramo derivado da Fase 2
- Test: `tests/services/test_origem_short.py`, `tests/executors/test_pesquisa.py`

**Interfaces:**
- Produces:
  - `class OrigemShort(BaseModel)`: `origem_run_id: str`, `origem_tema: str`
  - `class LongoVinculado(BaseModel)`: `video_id: str`, `fonte: Literal["forge", "manual"]`, `titulo: str | None`, `publicar_em: str | None`
  - `ler_origem(run_dir: Path) -> OrigemShort | None`
  - `extrair_video_id(texto: str) -> str`: levanta `ValueError` quando não encontra ID. O ID tem 11 caracteres de `[A-Za-z0-9_-]`.
  - `gravar_longo_manual(run_dir: Path, texto: str) -> LongoVinculado`: grava `video/longo-manual.json` de forma atômica, como `publicacao._gravar`.
  - `resolver_longo(run_dir: Path, runs_root: Path) -> LongoVinculado | None`: primeiro tenta `ler_estado(runs_root / origem_run_id)`, desde que o estado tenha `video_id`, preenchendo `titulo` e `publicar_em` a partir dele. Depois tenta o manual. Sem nenhum dos dois, devolve `None`.
- O `ResearchExecutor` derivado grava `video/origem.json` (`OrigemShort`) e o registra como artefato `origem_short`.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("texto", ["https://youtu.be/dQw4w9WgXcQ", "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=1",
    "https://www.youtube.com/shorts/dQw4w9WgXcQ", "https://studio.youtube.com/video/dQw4w9WgXcQ/edit", "dQw4w9WgXcQ"])
def test_extrai_id(texto): assert extrair_video_id(texto) == "dQw4w9WgXcQ"
def test_texto_sem_id_falha(): with pytest.raises(ValueError): extrair_video_id("meu vídeo")
def test_publicacao_do_forge_vence_manual(tmp_path): ...
def test_sem_vinculo_devolve_none(tmp_path): ...
def test_short_do_zero_sem_origem(tmp_path): assert ler_origem(tmp_path) is None
def test_pesquisa_derivada_grava_origem(...): assert ler_origem(run_dir).origem_run_id == "longo-1"
```

- [ ] **Step 2: Run** os dois arquivos. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(shorts): vínculo do Short derivado com o vídeo longo`

---

### Task 2: Consulta da situação do longo no YouTube

**Files:**
- Modify: `src/forge/services/youtube.py`
- Test: `tests/services/test_youtube.py`, ou o arquivo de teste do cliente que já existe

**Interfaces:**
- Produces: `YouTubeClient.situacao_video(video_id: str) -> dict`, que devolve `{"titulo": str, "privacidade": "public" | "private" | "unlisted", "publicar_em": str | None}`.
  - Usa `GET https://www.googleapis.com/youtube/v3/videos` com `part=snippet,status` e `id`.
  - Passa por `_com_tentativas` e `_cabecalhos`, no padrão de `meu_canal`.
  - `items` vazio levanta `YouTubeError("Vídeo longo não encontrado no YouTube (id …); confira o link")`.

- [ ] **Step 1: Write the failing tests** usando o transporte falso de httpx que os testes do cliente já usam:
  - vídeo público;
  - privado agendado, com `publishAt`;
  - `items` vazio.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(youtube): consultar situação de um vídeo`

---

### Task 3: Regra de ordem e link na descrição

**Files:**
- Modify: `src/forge/services/publicacao.py`, `src/forge/cli.py`, `src/forge/api/routes/publication.py`
- Test: `tests/services/test_publicacao.py`, `tests/test_cli_publicar.py`, os testes de publicação em `tests/api/`

**Interfaces:**
- Consumes: Tasks 1 e 2
- Produces:
  - `conferir_ordem_do_short(run_dir: Path, runs_root: Path, cliente, publicar_em: str | None) -> dict | None`. Devolve `None` quando a run não é derivada. Num derivado, devolve `{"video_id", "titulo"}` do longo, depois de aplicar a regra dos Global Constraints, e levanta `PublicacaoRecusada` com mensagem específica por caso:
    - "Publique o vídeo longo antes, ou informe o link dele"
    - "O vídeo longo está agendado para {data}; agende o Short para essa data ou depois"
    - "O vídeo longo ainda é privado e sem data; o Short só pode subir como privado"
  - `montar_metadados(embalagem, estado, settings, *, longo: dict | None = None) -> dict`: com `longo`, acrescenta `\n\nVídeo completo: {titulo} — https://youtu.be/{video_id}` à descrição.
  - `publicar(..., runs_root: Path | None = None)`: quando o estado ainda não tem `video_id` nem `upload_uri`, chama `conferir_ordem_do_short` antes do upload e repassa `longo` para `montar_metadados`. Retomada não confere de novo. Erro do cliente na conferência vira `etapa="falhou"` com o código do erro, no padrão dos outros erros.
  - `Publicador.iniciar` faz a mesma conferência de forma síncrona, com o cliente das credenciais escolhidas, antes de abrir a thread. Assim a API devolve o erro na hora. A rota de publicação transforma `PublicacaoRecusada` em 422, no padrão de erro que já usa.
  - A CLI `forge publicar` passa `runs_root=settings.studio_runs_dir`.
- `runs_root` vem de `settings.studio_runs_dir` na API e na CLI.

- [ ] **Step 1: Write the failing tests**

```python
def test_derivado_sem_longo_recusa(run_short_derivado, cliente_fake): ...
def test_longo_publico_aceita_privado_e_agendado(...)
def test_longo_agendado_exige_data_igual_ou_posterior(...)  # anterior recusa; igual aceita
def test_longo_privado_sem_data_so_privado(...)
def test_descricao_ganha_link_do_longo(...): assert "Vídeo completo: Título do longo — https://youtu.be/" in meta["snippet"]["description"]
def test_retomada_nao_reconfere(...)
def test_api_youtube_fora_na_conferencia_falha_sem_subir(...): assert cliente.uploads == [] and ler_estado(run).etapa == "falhou"
def test_short_do_zero_e_longo_inalterados(...)
def test_rota_devolve_422_quando_recusa(client, ...)
```

- [ ] **Step 2: Run** os arquivos. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(publicacao): Short derivado só vai ao ar depois do longo`

---

### Task 4: Vínculo manual, data sugerida e checklist na API

**Files:**
- Modify: `src/forge/api/routes/publication.py`
- Create: `src/forge/services/agenda_shorts.py`
- Test: `tests/services/test_agenda_shorts.py`, os testes de publicação em `tests/api/`

**Interfaces:**
- Consumes: Task 1; `ShortsRepository.listar` (Fase 2) para achar os irmãos
- Produces:
  - `sugerir_data(longo: LongoVinculado, irmaos: list[str], agora: datetime) -> str`. Entradas e saída em ISO UTC.
    - `irmaos` são os `publicar_em` já gravados dos outros Shorts da mesma origem.
    - Sempre devolve uma sugestão: o dono costuma liberar o longo à mão e o forge não fica sabendo; a conferência real no YouTube, no envio, é a autoridade.
    - A base é o maior valor entre a data do longo (quando há), os irmãos (só os com `video_id` e `publicar_em`) e `agora`. A sugestão é a base + 2 dias; mantém o horário do longo só quando isso não fica a menos de 2 dias da base, senão usa base + 2 dias exato.
  - O GET `/runs/{run_id}/publication` ganha `"short"`, que é `null` quando a run não é derivada. Num derivado:
    - `{"origem_run_id", "origem_tema", "longo": LongoVinculado | null, "sugestao_publicar_em": str | null}`
    - `"checklist": [{"id": "video_relacionado", "texto": "Vincular vídeo relacionado no YouTube Studio", "titulo_longo": ..., "url_studio": "https://studio.youtube.com/video/{short_video_id}/edit" | null}]`
  - `PUT /runs/{run_id}/shorts/longo`, corpo `{"link": str}`. Chama `gravar_longo_manual`: 422 quando não há ID, 409 quando a run não é derivada. Devolve o mesmo `"short"` do GET.
  - Os irmãos vêm das propostas `aprovada` dos lotes da run de origem (`ShortsRepository(db).listar(origem_run_id)`), lendo `ler_estado(runs_root / short_run_id)`, sem contar a própria run.

- [ ] **Step 1: Write the failing tests**

```python
def test_sugestao_dois_dias_depois_do_longo(): ...
def test_sugestao_depois_do_ultimo_irmao(): ...  # Review Focus 5
def test_sugestao_longo_privado_sem_data_parte_de_agora(): ...
def test_get_publication_expoe_short_e_checklist(client, run_derivada): ...
def test_get_publication_short_null_em_run_longa(client, run_longa): ...
def test_put_longo_manual(client, run_derivada): ...
def test_put_longo_texto_invalido_422(client, run_derivada): ...
```

- [ ] **Step 2: Run** os arquivos. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(publicacao): vínculo manual, data sugerida e checklist do Short`

---

### Task 5: Aba Publicação do Short no painel

**Files:**
- Modify: `web/components/publication.tsx`, o cliente de API e os tipos do web
- Test: `web/components/publication.test.tsx`

**Interfaces:**
- Consumes: Task 4

Comportamento, quando `view.short` não é `null`:
- Um bloco **Vídeo longo** no topo:
  - com `longo`, mostra o título (ou `origem_tema`), o link `https://youtu.be/{id}` e a data, quando há;
  - sem `longo`, mostra o texto "Publique o vídeo longo antes, ou informe o link dele" e um campo **Link do vídeo longo** com o botão **Salvar link**, que chama o PUT e mostra o erro 422 no padrão de erro da aba;
  - sem `longo`, o botão de envio fica desabilitado.
- Ao escolher **Agendar**, o campo de data vem preenchido com `sugestao_publicar_em` convertida para o fuso local. **Agendar** nunca é desabilitado pelo estado local; quando o longo não tem data conhecida, uma nota informa "Se o vídeo longo ainda for privado sem data, o envio agendado será recusado".
- Depois do envio concluído, o checklist mostra **Vincular vídeo relacionado no YouTube Studio**, com o título do longo e o link para o Studio. É um lembrete: não há checkbox persistente.
- Uma recusa 422 do POST aparece na aba, como os outros erros.
- O painel do longo e do Short do zero não muda.

- [ ] **Step 1: Write the failing tests**

```tsx
it("sem longo bloqueia envio e oferece link manual", ...)
it("salvar link chama o PUT e mostra erro 422", ...)
it("agendar vem preenchido com a sugestão", ...)
it("sem sugestão desabilita agendar com o motivo", ...)
it("após concluir mostra o checklist do vídeo relacionado", ...)
it("run longa não mostra bloco de vídeo longo", ...)
```

- [ ] **Step 2: Run** `cd web && npx vitest run publication`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `cd web && npm test && npx tsc --noEmit`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(studio): aba Publicação do Short derivado`

---

### Task 6: Aceite, documentação e encerramento da spec

**Files:**
- Test: `tests/services/test_publicacao.py`, ou o aceite em `tests/services/test_executors_acceptance.py`
- Modify:
  - `CLAUDE.md`: seção "Shorts", parte de publicação;
  - `docs/superpowers/specs/2026-11-23-shorts-design.md`: a linha "Estado:" passa a "aprovada e implementada", com as datas.

Comportamento:
- Teste de aceite, com um cliente YouTube falso:
  1. a run longa publicada agendada para D;
  2. a run derivada (da Fase 2) pede publicação para D−1 e recebe a recusa;
  3. pede para D+2 e sobe, com o link na descrição;
  4. o GET mostra o checklist com a URL do Studio do Short.
- `CLAUDE.md`, em poucas linhas:
  - a regra de ordem e de onde vem a situação do longo;
  - o link manual;
  - a linha na descrição;
  - o passo manual do vídeo relacionado, que é limite da API.

- [ ] **Step 1: Write** `test_short_derivado_publica_depois_do_longo`.
- [ ] **Step 2: Run.** Expected: PASS. Se falhar, corrija na Task que originou o defeito.
- [ ] **Step 3: Update** `CLAUDE.md` e a spec.
- [ ] **Step 4: Run** `uv run pytest -q && cd web && npm test`. Expected: PASS.
- [ ] **Step 5: Commit** `docs(shorts): publicação do derivado e encerramento da spec`
