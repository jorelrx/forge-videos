# Mente do canal, Fase 4: Plano e execução — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Mente passa a gerar vídeos (pauta aprovada pelo caminho do Board, sem revisão editorial), propor e aprovar Shorts derivados, agendar publicações segundo a regra por fluxo e propor promoção de fluxo; o criador decide numa fila de decisões e vê o calendário, com limite semanal e cancelamento de agendamento.

**Architecture:** Um serviço novo, `PlanoMente`, concentra tudo que a Mente faz fora da própria memória: gerar, aprovar Short, agendar, propor, sincronizar a fila, montar o calendário. As regras invioláveis da spec vivem nele (recusa = `RecusaRegra`), e as ferramentas só o chamam. A fila de decisões é sincronizada por código a partir das runs marcadas como da Mente (`config_snapshot["mente_canal"]`), não pelo modelo. Publicação, geração de lote e cancelamento entram por injeção (`ExecutoresMente`), para testar sem rede. A aprovação de pauta da Mente grava em `aprovacoes_pauta` com `origem='mente'` sem tocar o rascunho do Board do criador.

**Tech Stack:** Python 3.12, pydantic v2, SQLite (migrações em `repositories/migrations.py`), FastAPI, LangGraph (laço da Mente existente), YouTube Data API via `YouTubeClient` (httpx), Next.js + Vitest no painel.

**Spec:** [docs/superpowers/specs/2026-11-26-mente-do-canal-design.md](../specs/2026-11-26-mente-do-canal-design.md) — seções "Decisões do criador", "Regras invioláveis", "Página Mente", "Fases › Fase 4".

## Global Constraints

- Prefixo `mente_canal` em tabelas, módulos, settings (`FORGE_MENTE_CANAL_*`) e eventos novos; nunca `mente_*` puro.
- Migração nova é v14 (`_upgrade_v13_to_v14`, chave `13` em `MIGRATIONS`).
- Português em nomes de domínio e logs; `structlog` com `key=value`, nunca f-string em log.
- Testes com modelo falso e sem rede; publicação, lote e cancelamento entram por `ExecutoresMente` injetado.
- `agendar_publicacao` recusa run cujo fluxo (id **e** versão) não esteja `aprovado`, salvo decisão `video` daquela run aprovada pelo criador.
- Publicação da Mente é sempre agendada: `publicar_em` obrigatório, com fuso, e ≥ agora + `FORGE_MENTE_CANAL_ANTECEDENCIA_HORAS` (padrão 12). Nunca `public` imediato.
- Limite semanal configurável: `FORGE_MENTE_CANAL_MAX_GERACOES_SEMANA` (padrão 3, runs criadas pela Mente nos últimos 7 dias) e `FORGE_MENTE_CANAL_MAX_PUBLICACOES_SEMANA` (padrão 3, publicações da Mente em qualquer janela de 7 dias por `publicar_em`).
- Run da Mente que falha (gate reprovado) vai para a fila como `run_reprovada`; nunca é publicada.
- Nenhuma ferramenta promove, rebaixa, altera instruções de fluxo, escreve em `skills/`/`prompts/` ou cancela agendamento. Promoção e cancelamento são ações do criador na página.
- Mente pausada: nenhuma ferramenta de escrita (gerar, aprovar Short, agendar, propor), inclusive em conversa. Leituras seguem.
- Gerar vídeo passa pela fila e pelo broker como qualquer run (`ControlPlaneService.enfileirar`); a Mente não toca GPU. Sem `revisao_editorial` no snapshot.
- Toda rota sob `exigir_canal`; escrita exige origem do Studio (middleware existente). Cada decisão do criador grava evento com a conta.
- Texto vindo do YouTube ou do modelo de Shorts que volta ao modelo da Mente leva `AVISO_DADOS` e passa por `LIMITE_SAIDA`.

## Decisões deste plano (rulings)

1. **Mente não mexe no rascunho do Board.** `gerar_video` não usa `BoardRepository.aprovar` (que substitui o rascunho e perderia o que o criador edita). Grava direto em `aprovacoes_pauta` com `origem='mente'`, `mente_sessao_id`, `revisao=0` e `conta_id` = dono, e enfileira na mesma transação. A unicidade `(conta, canal, revisao)` passa a valer só para `origem='criador'` (índice parcial; a tabela é reconstruída na v14). O episódio aparece no Board do dono pela lista de aprovações, já existente.
2. **Só vídeo longo em `gerar_video`.** Short sai por `gerar_shorts_derivados` + `aprovar_short` (caminho de lotes existente). Short do zero pela Mente fica fora.
3. **Marca da Mente na run:** `config_snapshot["mente_canal"] = {"sessao_id": str | None}`. Runs sem a marca são do criador: a Mente não as agenda (`run_de_outro_autor`) e não entram na fila.
4. **Fila sincronizada por código.** `sincronizar_decisoes` cria (idempotente) `run_reprovada` para run da Mente `failed` e `video` para run da Mente `completed`, sem publicação iniciada, cujo fluxo não está `aprovado`. Roda no início de cada sessão, no GET da fila e dentro de `agendar_publicacao`.
5. **Decisão `video` aprovada não agenda sozinha:** a aprovação registra; a Mente agenda no próximo ciclo (ou o criador publica pela aba Publicação). Custo: até um dia de espera. Recusada guarda motivo e entra em `recusas_recentes` no contexto dos ciclos.
6. **Promoção pela fila:** `propor_promocao` cria decisão `promocao` com os números do placar preenchidos pelo código (nunca pelo modelo). Aprovar a decisão chama `ExperimentosMente.decidir("aprovar")` com a conta do criador; versão já aprovada por outro caminho não falha (log).
7. **Limite de publicações por data de publicação**, não por momento do pedido: nenhuma janela de 7 dias pode ter mais que o limite de `publicar_em` da Mente. Gerações contam por `created_at` das runs marcadas nos últimos 7 dias, Shorts incluídos.
8. **Cancelar agendamento** = `videos.update` para `privacyStatus=private` sem `publishAt`, preservando os outros campos de `status`; `publicacao.json` ganha `agendamento_cancelado_em` e perde `publicar_em`. Usa a credencial da conta que clicou. A Mente não reagenda: `verificar_pedido` já recusa run concluída (`ja_publicado`).
9. **Player na fila:** o item `video` linka para a página da run (que já tem player e aba Publicação), sem player embutido. Custo: um clique a mais.
10. **`workflow_version`/`git_commit` das runs da Mente** vêm de `ApiServices` (rota passa; o agendador recebe de `criar_app`); padrão `1`/`"scaffold"`, os valores atuais de `build_api_services`.
11. **Estado do fluxo no Board e no formulário de vídeo** (adiado da Fase 3): rótulo de estado ao lado do nome. Nada é bloqueado para o criador: a trava de publicação é só da Mente.

## Review Focus

1. **Rascunho do Board do criador intocado quando a Mente gera** — revisão, pauta e conversa do `boards_criativos` iguais antes e depois; a aprovação da Mente aparece em `aprovacoes_do_canal`; uma aprovação do criador na revisão 0 continua idempotente e não devolve a da Mente. Teste em Task 2.
2. **Fluxo rebaixado depois de gerar, ou aprovado e depois rebaixado** — o estado é lido na hora do `agendar_publicacao`; sem decisão `video` aprovada a run é recusada (`requer_aprovacao`). Teste em Task 3.
3. **Três publicações pedidas em dias diferentes para a mesma semana** — a terceira além do limite é recusada mesmo que os pedidos venham em dias diferentes. Teste em Task 1 (cálculo) e Task 3.
4. **`publicar_em` sem fuso, no passado ou a menos de 12 h; Short derivado antes do longo** — recusas `antecedencia_minima` (sem fuso falha na validação da entrada) e `ordem_do_short` (de `OrdemDoShortRecusada`), sem upload. Teste em Task 3.
5. **Sincronização repetida ou concorrente** — índices únicos impedem decisão duplicada por run; promoção pendente repetida é recusada (`proposta_pendente`). Teste em Task 1 e Task 3.

---

### Task 1: Domínio, migração v14, repositórios e settings

**Files:**
- Create: `src/forge/domain/mente_canal_plano.py`
- Modify: `src/forge/domain/mente_canal.py` (`AcaoEvento` ganha `decisao_aprovada`, `decisao_recusada`, `decisao_dispensada`, `agendamento_cancelado`)
- Modify: `src/forge/repositories/migrations.py`, `src/forge/repositories/schema.py` (lista de tabelas)
- Modify: `src/forge/repositories/board_criativo.py` (`aprovar` filtra `origem='criador'`; `_aprovacao` expõe `origem` e `mente_sessao_id`; nova `aprovar_pela_mente`)
- Create: `src/forge/repositories/mente_canal_plano.py`
- Modify: `src/forge/infrastructure/config.py` (`mente_canal_antecedencia_horas: int = 12` `ge=1`; `mente_canal_max_geracoes_semana: int = 3` `ge=0`; `mente_canal_max_publicacoes_semana: int = 3` `ge=0`)
- Test: `tests/domain/test_mente_canal_plano.py`, `tests/repositories/test_mente_canal_plano.py`, `tests/repositories/test_board_criativo*.py` (o arquivo existente do Board)

**Interfaces:**
- Produces (domain/mente_canal_plano.py):
  - `TipoDecisao = Literal["video", "promocao", "run_reprovada"]`; `EstadoDecisao = Literal["pendente", "aprovada", "recusada", "dispensada"]`; `AcaoDecisao = Literal["aprovar", "recusar", "dispensar"]`.
  - `class DecisaoInvalida(ValueError)`.
  - `resolver(tipo: TipoDecisao, atual: EstadoDecisao, acao: AcaoDecisao) -> EstadoDecisao` — só de `pendente`; `video`/`promocao`: `aprovar`→`aprovada`, `recusar`→`recusada`; `run_reprovada`: `dispensar`→`dispensada`; o resto levanta `DecisaoInvalida`.
  - `cabe_no_limite_semanal(datas: list[datetime], nova: datetime, limite: int) -> bool` — `False` se alguma janela `[s, s + 7 dias)` que contém `nova` passa a ter mais que `limite` datas (contando `nova`). Janelas candidatas: começam em `nova` ou em cada data `d` com `nova - 7 dias < d <= nova`. `limite == 0` → sempre `False`.
  - `class NovaPautaMente(BaseModel)` (`extra="forbid"`): `fluxo_id: FluxoId`; os campos de `Pauta` com os tipos de `domain/board_criativo.py` (`tema` e `promessa` obrigatórios não vazios; `blocos` 1–12); `justificativa: str` aparada, 1–2000; `licoes: list[int]` máx. 10, padrão `[]`. Método `pauta() -> Pauta`.
  - `class AgendarPublicacao(BaseModel)` (`extra="forbid"`): `run_id: str` (`^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$`), `publicar_em: AwareDatetime`, `titulo: int | None = None` (1–10, índice 1-based em `embalagem.titulos`).
  - `class PropostaPromocao(BaseModel)` (`extra="forbid"`): `fluxo_id: FluxoId`, `versao: str` (`^[0-9a-f]{12}$`), `argumento: str` aparado 1–2000.
- Produces (repositories/board_criativo.py):
  - `aprovar_pela_mente(db, conta: str, canal: str, pauta: Pauta, fluxo_id: str, sessao_id: str | None, criar_run: Callable[[object, str], str]) -> dict` — transação `immediate`; `KeyError` se `(conta, canal)` não está em `acesso_canais`; `criar_run(conn, aprovacao_id) -> run_id`; INSERT com `revisao=0`, `origem='mente'`; não lê nem grava `boards_criativos`. Devolve o dict de `_aprovacao`.
  - `_aprovacao(row)` ganha `"origem"` e `"mente_sessao_id"`.
- Produces (repositories/mente_canal_plano.py) `class PlanoRepository(db)`:
  - `criar_decisao(canal, tipo, *, titulo: str, detalhe: dict, quando: datetime, run_id=None, fluxo_id=None, versao=None, sessao_id=None) -> tuple[dict, bool]` — idempotente pelos índices únicos (devolve a existente e `False`).
  - `decisao(canal, decisao_id) -> dict | None`; `decisoes(canal, estado: EstadoDecisao | None = None, limite: int = 50) -> list[dict]` (mais novas primeiro); `decisao_da_run(canal, run_id, tipo) -> dict | None`; `promocao_pendente(canal, fluxo_id, versao) -> dict | None`; `recusas_recentes(canal, limite: int) -> list[dict]`; `pendentes(canal) -> int`.
  - `resolver(canal, decisao_id, acao, *, conta: str, motivo: str | None, quando) -> dict` — transação `immediate`: lê, aplica `resolver()` do domínio, grava `estado`, `motivo`, `decidido_por`, `decidido_em` e o evento `decisao_<estado>` por `MenteRepository._registrar_evento(conn, ...)` com `detalhe = json.dumps({"decisao_id", "tipo", "run_id", "fluxo_id", "versao", "motivo"})`. `KeyError` se não existe no canal.
  - `registrar_publicacao(canal, run_id, *, sessao_id, publicar_em: datetime, titulo: str, quando) -> None`; `publicacoes(canal) -> list[dict]`.
  - Dicts de decisão: `id, canal_id, tipo, estado, run_id, fluxo_id, versao, sessao_id, titulo, detalhe (decodificado), motivo, decidido_por, decidido_em, criada_em`.
- Schema v14:
  - `aprovacoes_pauta` reconstruída (criar nova, copiar, `DROP`, `ALTER ... RENAME`) com as colunas atuais + `origem TEXT NOT NULL DEFAULT 'criador' CHECK(origem IN ('criador','mente'))` + `mente_sessao_id TEXT REFERENCES mente_canal_sessoes(id)`, sem o `UNIQUE` de tabela; `CREATE UNIQUE INDEX idx_aprovacoes_pauta_revisao ON aprovacoes_pauta(conta_id, canal_id, revisao) WHERE origem='criador'`; recriar `idx_aprovacoes_pauta_run`.
  - `mente_canal_decisoes(id TEXT PRIMARY KEY, canal_id TEXT NOT NULL, tipo CHECK(3 tipos), estado CHECK(4 estados) DEFAULT 'pendente', run_id TEXT REFERENCES runs(id), fluxo_id TEXT, versao TEXT, sessao_id TEXT REFERENCES mente_canal_sessoes(id), titulo TEXT NOT NULL, detalhe_json TEXT NOT NULL DEFAULT '{}', motivo TEXT, decidido_por TEXT, decidido_em TEXT, criada_em TEXT NOT NULL)`; `UNIQUE INDEX (canal_id, tipo, run_id) WHERE run_id IS NOT NULL`; `UNIQUE INDEX (canal_id, fluxo_id, versao) WHERE tipo='promocao' AND estado='pendente'`.
  - `mente_canal_publicacoes(run_id TEXT PRIMARY KEY REFERENCES runs(id), canal_id TEXT NOT NULL, sessao_id TEXT REFERENCES mente_canal_sessoes(id), publicar_em TEXT NOT NULL, titulo TEXT NOT NULL, criada_em TEXT NOT NULL)`.

- [ ] **Step 1: Testes de domínio que falham** — `tests/domain/test_mente_canal_plano.py`:
  - `test_resolver_tabela`: as quatro transições válidas; `dispensar` em `video`, `aprovar` em `run_reprovada` e qualquer ação fora de `pendente` levantam `DecisaoInvalida`.
  - `test_limite_semanal_por_janela`: limite 3, datas `[seg 10h, qua 10h, sex 10h]` da mesma semana; nova no sábado seguinte 10h (5 dias depois de seg) → `False`; nova na segunda seguinte 10h01 (7 dias + 1 min depois da primeira) → `True`; limite 0 → `False`; lista vazia e limite 1 → `True`.
  - `test_nova_pauta_mente_valida`: sem `blocos` falha; `promessa` só espaços falha; 11 lições falha; `extra` falha; `pauta()` devolve `Pauta` com os campos.
  - `test_agendar_exige_fuso`: `publicar_em="2026-12-01T10:00:00"` falha; com `-03:00` passa; `titulo=0` falha.
- [ ] **Step 2: Rodar e ver falhar** — `uv run pytest tests/domain/test_mente_canal_plano.py -v` → ImportError.
- [ ] **Step 3: Implementar o domínio.**
- [ ] **Step 4: Testes de repositório que falham** — `tests/repositories/test_mente_canal_plano.py` (banco em `tmp_path`, `init_db`):
  - `test_migracao_v14_preserva_aprovacoes`: banco migrado até v13 com uma aprovação; depois da v14 a linha existe com `origem='criador'`, e as duas tabelas novas existem; schema version 14.
  - `test_aprovar_pela_mente_nao_toca_rascunho`: rascunho do dono gravado (revisão 5, pauta preenchida); `aprovar_pela_mente` cria aprovação `origem='mente'` e chama `criar_run` com a conexão; `boards_criativos.dados` byte a byte igual; `aprovacoes_do_canal(db, dono, canal)` traz a da Mente.
  - `test_aprovacao_do_criador_na_revisao_0_nao_colide`: depois de uma aprovação da Mente (revisão 0), `BoardRepository.aprovar(0, ...)` do criador cria a própria (não devolve a da Mente); repetir devolve a do criador com `criada=False`.
  - `test_aprovar_pela_mente_sem_acesso`: conta sem linha em `acesso_canais` → `KeyError`, nada gravado.
  - `test_criar_decisao_idempotente`: mesma `(canal, "video", run_id)` duas vezes → mesma id, segunda com `False`; promoção pendente duplicada idem; depois de recusada, nova promoção da mesma versão é criada.
  - `test_resolver_grava_evento_e_conta`: recusar `video` com motivo → `estado='recusada'`, `decidido_por` = conta, evento `decisao_recusada` com detalhe JSON; resolver de novo → `DecisaoInvalida` e um só evento; id de outro canal → `KeyError`.
  - `test_recusas_recentes_e_pendentes`.
- [ ] **Step 5: Implementar migração, repositórios e settings**; rodar `uv run pytest tests/domain/test_mente_canal_plano.py tests/repositories -q` → PASS (testes que conferem a versão do schema passam a esperar 14).
- [ ] **Step 6: Commit** — `feat(mente-canal): fila de decisões, publicações da Mente e aprovação de pauta com origem (v14)`.

### Task 2: Geração pela Mente (vídeo longo e Shorts derivados)

**Files:**
- Modify: `src/forge/services/board_criativo.py` (`snapshot_de_pauta`), `src/forge/api/routes/board.py` (usa a função; comportamento igual)
- Modify: `src/forge/services/shorts.py` (`aprovar_propostas`, `ErroShorts`), `src/forge/api/routes/shorts.py` (usa a função; respostas iguais)
- Create: `src/forge/services/mente_canal_plano.py` (primeira metade)
- Test: `tests/services/test_mente_canal_plano.py` (os testes de rota existentes do Board e dos Shorts continuam passando sem mudança)

**Interfaces:**
- Consumes: Task 1 inteira; `ControlPlaneService.enfileirar`; `FluxosGeracaoRepository.obter`; `EstudosRepository.licoes/registrar_aplicacao(conn=)`; `ShortsRepository.reservar_lote/listar`, `LoteEmAndamento`; `shorts.elegivel/sha_roteiro/gerar_lote/snapshot_do_short`; `ExperimentosRepository.versao`; `RecusaRegra`.
- Produces:
  - `snapshot_de_pauta(fluxo: FluxoGeracao, pauta: Pauta, aprovacao_id: str, revisao: int) -> dict` — o que `_snapshot_aprovado` monta hoje.
  - `class ErroShorts(Exception)` com `status: int`, `codigo: str`, `mensagem: str`; `aprovar_propostas(db, run_id: str, proposta_ids: list[str], *, workflow_version: int, git_commit: str, extra_snapshot: dict | None = None) -> list` — a lógica atual da rota (códigos `run_inelegivel_shorts` 409, `proposta_desconhecida` 422, `proposta_descartada` 409, `lote_desatualizado` 409); `extra_snapshot` é mesclado no snapshot de cada run nova.
  - `MARCA_MENTE = "mente_canal"`.
  - `@dataclass(frozen=True) class ExecutoresMente`: `gerar_lote: Callable[[str, Path, str], None]` (lote_id, run_dir, sha; não bloqueia), `publicar: Callable[[Path, str, datetime], None]`, `cancelar_agendamento: Callable[[str], None]` (video_id).
  - `executores_reais(db, settings, canal: str, conta: str, *, publicador=None) -> ExecutoresMente` — `gerar_lote` abre thread daemon com `shorts.gerar_lote(ShortsRepository(db), lote_id, run_dir, settings, None, sha)`; `publicar` = `(publicador or Publicador(settings, canais=AcessoCanais(db, conta, settings))).iniciar(run_dir, titulo=, publicar_em=, canal_id=canal, canais=AcessoCanais(db, conta, settings))`; `cancelar_agendamento` = `YouTubeClient` da credencial `AcessoCanais(db, conta, settings).credenciais(canal)` (Task 3 escreve o método do cliente).
  - `class PlanoMente.__init__(self, db, settings, canal: str, *, dono: str, sessao_id: str | None = None, executores: ExecutoresMente | None = None, workflow_version: int = 1, git_commit: str = "scaffold", agora: Callable[[], datetime] = ...)` (sem `executores` usa `executores_reais(db, settings, canal, dono)` na primeira necessidade).
  - `PlanoMente.gerar_video(e: NovaPautaMente) -> dict` — ordem das recusas: `limite_semanal_geracoes` (`geracoes_semana() >= max`), `fluxo_desconhecido`, `licao_desconhecida`, `sem_acesso` (KeyError de `aprovar_pela_mente`). Snapshot = `snapshot_de_pauta(fluxo, pauta, aprovacao_id, 0)` + `{"mente_canal": {"sessao_id": ...}}`; `tema=pauta.tema`, `tese=pauta.promessa`, `priority=50`; lições citadas ganham `{"tipo": "video", "run_id", "sessao_id", "em"}` pela mesma conexão. Devolve `{"run_id", "aprovacao_id", "fluxo_id", "versao", "estado_fluxo", "publicacao": "automatica" | "requer_aprovacao"}`.
  - `PlanoMente.gerar_shorts_derivados(run_id: str) -> dict` — recusas `run_desconhecida` (outra run ou outro canal), `run_inelegivel_shorts`, `lote_em_andamento`; chama `executores.gerar_lote`; devolve `{"lote_id", "estado": "gerando"}`. Não conta no limite.
  - `PlanoMente.propostas_short(run_id: str) -> dict` — `{"lotes": [...]}` como o GET da rota (com `desatualizado`); `run_desconhecida` para outro canal.
  - `PlanoMente.aprovar_short(proposta_id: str) -> dict` — acha lote e run da proposta (desconhecida ou de outro canal → `proposta_desconhecida`), `limite_semanal_geracoes`, `aprovar_propostas(..., extra_snapshot={"mente_canal": {...}})`; `ErroShorts.codigo` vira o código da recusa. Devolve `{"run_id"}`.
  - `PlanoMente.geracoes_semana() -> int` — runs do canal com a marca e `created_at >= agora - 7 dias`.

- [ ] **Step 1: Testes que falham** — `tests/services/test_mente_canal_plano.py` (banco em `tmp_path`, `init_db`, conta e canal em `acesso_canais`, executores falsos que registram chamadas):
  - `test_gerar_video_enfileira_sem_tocar_board`: run criada com snapshot contendo `fluxo_geracao`, `pauta_aprovada` e `mente_canal`, sem `revisao_editorial`; aprovação `origem='mente'`; rascunho do Board intocado; `publicacao == "requer_aprovacao"` com fluxo experimental e `"automatica"` depois de aprovar a versão pelo repositório.
  - `test_gerar_video_recusas`: fluxo de outro canal → `fluxo_desconhecido`; lição inexistente → `licao_desconhecida` sem run criada; dono sem acesso → `sem_acesso`.
  - `test_limite_de_geracoes`: `max_geracoes_semana=1`; segunda chamada → `limite_semanal_geracoes`; run marcada criada há 8 dias não conta.
  - `test_gerar_shorts_derivados`: longo concluído com `video/roteiro.json` → lote reservado e `gerar_lote` chamado com `(lote_id, run_dir, sha)`; segunda chamada → `lote_em_andamento`; run de outro canal → `run_desconhecida`; run `short` → `run_inelegivel_shorts`.
  - `test_aprovar_short_marca_e_conta`: proposta de lote pronto → run nova com `formato: short` e `mente_canal`; conta em `geracoes_semana()`; proposta descartada → `proposta_descartada`.
- [ ] **Step 2: Rodar e ver falhar.**
- [ ] **Step 3: Extrair `snapshot_de_pauta` e `aprovar_propostas`** sem mudar as rotas; `uv run pytest tests/api -k "board or shorts" -q` → PASS.
- [ ] **Step 4: Implementar a primeira metade de `PlanoMente`**; rodar os testes do Step 1 → PASS.
- [ ] **Step 5: Commit** — `feat(mente-canal): Mente gera vídeo pela pauta e aprova Shorts derivados`.

### Task 3: Publicação, fila de decisões, calendário e cancelamento

**Files:**
- Modify: `src/forge/services/mente_canal_plano.py` (segunda metade)
- Modify: `src/forge/services/youtube.py` (`cancelar_agendamento`)
- Modify: `src/forge/services/publicacao.py` (`EstadoPublicacao.agendamento_cancelado_em: str | None = None`; `marcar_agendamento_cancelado(run_dir, quando: datetime) -> EstadoPublicacao`, sob o mesmo `FileLock` de `publicar`)
- Test: `tests/services/test_mente_canal_plano.py`, `tests/services/test_youtube.py` (ou o arquivo de testes do cliente existente), `tests/services/test_publicacao.py`

**Interfaces:**
- Consumes: Tasks 1–2; `publicacao.ler_estado`, `JaPublicado`, `PublicacaoEmAndamento`, `PublicacaoRecusada`, `OrdemDoShortRecusada`, `CanalDesconhecido`; `YouTubeAuthError`, `YouTubeQuotaError`, `YouTubeError`; `Embalagem` (`video/embalagem.json`); `ExperimentosMente.versoes/placar_compacto/decidir`; `TransicaoInvalida`.
- Produces:
  - `YouTubeClient.cancelar_agendamento(video_id: str) -> None` — GET `videos?part=status&id=`; PUT `videos?part=status` com `{"id": video_id, "status": {**status_lido sem "publishAt", "privacyStatus": "private"}}`; vídeo inexistente → `YouTubeError`.
  - `PlanoMente.estado_fluxo(snapshot: dict) -> tuple[str, str, EstadoFluxo]` (`versao_da_run` + `ExperimentosRepository.versao`; ausente = `experimental`).
  - `PlanoMente.sincronizar_decisoes() -> int` (quantas criou) — runs do canal com a marca: `failed` → `run_reprovada` (`titulo` = tema, `detalhe {"status"}`); `completed`, `ler_estado` sem `upload_uri` nem `video_id`, fluxo não `aprovado` → `video` (`titulo` = primeiro título da embalagem ou tema; `detalhe {"fluxo_id", "versao", "estado_fluxo", "formato"}`). Publicação ilegível vira log e pula a run.
  - `PlanoMente.agendar_publicacao(e: AgendarPublicacao) -> dict` — recusas, nesta ordem: `run_desconhecida`, `run_de_outro_autor`, `run_nao_concluida`, `antecedencia_minima` (`publicar_em < agora + antecedência`), `recusada_pelo_criador` (decisão `video` recusada; mensagem traz o motivo), `requer_aprovacao` (fluxo não aprovado e sem decisão `video` aprovada; sincroniza antes e a mensagem traz o id da decisão), `limite_semanal_publicacoes` (`cabe_no_limite_semanal` sobre `publicar_em` de `PlanoRepository.publicacoes`), `titulo_invalido`; depois `executores.publicar(run_dir, titulo, publicar_em)` com o mapa `JaPublicado`→`ja_publicado`, `PublicacaoEmAndamento`→`publicacao_em_andamento`, `OrdemDoShortRecusada`→`ordem_do_short`, `PublicacaoRecusada`→`publicacao_recusada`, `YouTubeAuthError`/`CanalDesconhecido`→`reconectar`, `YouTubeQuotaError`→`cota_youtube`, outro `YouTubeError`→`youtube_erro`. Sucesso grava `registrar_publicacao` e devolve `{"run_id", "publicar_em", "titulo", "estado": "enviando"}`.
  - `PlanoMente.propor_promocao(e: PropostaPromocao) -> dict` — recusas `fluxo_desconhecido` (versão ausente de `versoes()`), `ja_aprovado`, `sem_amostra` (soma de `d7.amostra` da versão no placar = 0), `proposta_pendente`; `detalhe = {"argumento", "placar": [entradas compactas da versão]}`; devolve `{"decisao_id"}`.
  - `PlanoMente.decisoes(estado=None, limite=50) -> list[dict]`; `PlanoMente.recusas_recentes(limite=10) -> list[dict]`.
  - `PlanoMente.resolver_decisao(decisao_id, acao: AcaoDecisao, *, conta: str, motivo: str | None) -> dict` — `recusar` exige motivo aparado 1–500 (`ValueError`); motivo acima de 500 em qualquer ação → `ValueError`; `promocao` aprovada chama `ExperimentosMente(db, settings, canal, agora=...).decidir(fluxo_id, versao, "aprovar", conta=conta, motivo=None)` e engole `TransicaoInvalida` com log.
  - `PlanoMente.calendario() -> dict` — `{"agendados": [...], "em_producao": [...], "prontos": [...]}`. Agendados: runs do canal (de qualquer autor) com `publicar_em` futuro e etapa ≠ `falhou`, ordenados por data: `{"run_id", "titulo", "formato", "publicar_em", "video_id", "etapa", "origem": "mente" | "criador", "fluxo": {"id", "versao", "nome", "estado"}, "pode_cancelar"}` (`pode_cancelar` = etapa `concluida` com `video_id`). Em produção: runs da Mente em `queued/preparing/running/pausing/paused/validating`. Prontos: runs da Mente `completed` sem publicação iniciada, com a decisão `video` quando houver.
  - `PlanoMente.cancelar_agendamento(run_id: str, *, conta: str) -> dict` — usa `self.executores` (a rota monta o `PlanoMente` com os executores da conta que clicou); run do canal com agendamento cancelável, senão `DecisaoInvalida("sem_agendamento")`; `executores.cancelar_agendamento(video_id)`; `marcar_agendamento_cancelado`; evento `agendamento_cancelado` com a conta e `detalhe {"run_id", "video_id", "publicar_em"}`. Erros do YouTube sobem como estão.
  - `PlanoMente.uso_semana() -> dict` — `{"geracoes", "max_geracoes", "publicacoes_7_dias", "max_publicacoes"}` (`publicacoes_7_dias` = publicações da Mente com `publicar_em` em `[agora, agora + 7 dias)`).

- [ ] **Step 1: Testes que falham** (runs e `publicacao.json`/`embalagem.json` montados em `tmp_path`, executores falsos):
  - `test_fluxo_aprovado_agenda_sozinho`: run da Mente concluída, versão aprovada, `publicar_em` = agora + 13 h → `publicar` chamado com o título 1 da embalagem; `mente_canal_publicacoes` tem a linha.
  - `test_experimental_vai_para_fila`: mesma run com fluxo experimental → `requer_aprovacao`, `publicar` não chamado, decisão `video` pendente; aprovar a decisão (conta X) e repetir → agenda.
  - `test_rebaixado_depois_de_gerar`: versão aprovada e depois rebaixada → `requer_aprovacao`.
  - `test_recusas_de_agenda`: run do criador → `run_de_outro_autor`; `failed` → `run_nao_concluida`; agora + 11 h → `antecedencia_minima`; decisão recusada → `recusada_pelo_criador` com o motivo na mensagem; `titulo=9` com 3 títulos → `titulo_invalido`; executor levantando `OrdemDoShortRecusada` → `ordem_do_short` e nada registrado.
  - `test_limite_de_publicacoes_por_semana_de_publicacao`: limite 2; publicações registradas para seg e qua; pedido para sex da mesma semana → `limite_semanal_publicacoes`; pedido para a segunda 8 dias depois → agenda.
  - `test_sincronizar_e_idempotente`: run da Mente `failed` e outra `completed` experimental → 2 decisões; segunda chamada → 0; run do criador `failed` → nenhuma.
  - `test_propor_promocao`: sem vídeo medido → `sem_amostra`; com janela d7 gravada → decisão com `placar` do código; repetir → `proposta_pendente`; versão aprovada → `ja_aprovado`; aprovar a decisão → versão `aprovado` e evento `fluxo_aprovado` com a conta.
  - `test_calendario`: agendado futuro do criador aparece com `origem="criador"`; agendado passado não; run da Mente `queued` em `em_producao`; concluída sem publicação em `prontos`.
  - `test_cancelar_agendamento`: chama o executor com o `video_id`, `publicacao.json` perde `publicar_em` e ganha `agendamento_cancelado_em`, evento gravado; run sem agendamento → `DecisaoInvalida`.
  - `tests/services/test_youtube*.py::test_cancelar_agendamento_preserva_status` (httpx `MockTransport`): status lido `{"privacyStatus": "private", "publishAt": "...", "selfDeclaredMadeForKids": false, "license": "youtube"}` → corpo do PUT sem `publishAt`, com os outros campos.
- [ ] **Step 2: Rodar e ver falhar.**
- [ ] **Step 3: Implementar**; rodar `uv run pytest tests/services -k "plano or youtube or publicacao" -q` → PASS.
- [ ] **Step 4: Commit** — `feat(mente-canal): agendar com regra por fluxo, fila de decisões, calendário e cancelamento`.

### Task 4: Ferramentas, sessão e prompts

**Files:**
- Modify: `src/forge/services/mente_canal_ferramentas.py` (`montar_ferramentas(..., plano: PlanoMente | None = None)`)
- Modify: `src/forge/services/mente_canal.py` (`_executar`/`executar_sessao` ganham `executores: ExecutoresMente | None = None`, `workflow_version: int = 1`, `git_commit: str = "scaffold"`; sincroniza a fila antes do laço; contexto do ciclo)
- Modify: `src/forge/api/routes/mente_canal.py` (`_agendar` passa `services.workflow_version`, `services.git_commit`, `getattr(app.state, "executores_mente", None)`), `src/forge/services/agenda_mente_canal.py` e `src/forge/api/__main__.py` (o agendador recebe `workflow_version`/`git_commit` dos `services` do app)
- Modify: `src/forge/prompts/mente_canal_sistema.md`, `mente_canal_ciclo_diario.md`, `mente_canal_ciclo_semanal.md`, `mente_canal_ciclo_manual.md`
- Test: `tests/services/test_mente_canal_ferramentas.py`, `tests/services/test_mente_canal.py` (ou os arquivos onde os testes da sessão já vivem)

**Interfaces:**
- Consumes: `PlanoMente` (Tasks 2–3).
- Produces — ferramentas (nome: entrada → saída):
  - Leitura, sempre: `listar_decisoes` (`EntradaDecisoes`: `estado: EstadoDecisao | None`, `limite` 1–50) → `{"decisoes": [...]}`; `calendario` (`EntradaVazia`) → `plano.calendario()`; `propostas_short` (`EntradaRun`: `run_id`) → `plano.propostas_short`.
  - Escrita, só sem pausa (em ciclo e em conversa): `gerar_video` (`NovaPautaMente`), `gerar_shorts_derivados` (`EntradaRun`), `aprovar_short` (`EntradaProposta`: `proposta_id`), `agendar_publicacao` (`AgendarPublicacao`), `propor_promocao` (`PropostaPromocao`). Descrições listam as recusas de cada uma e dizem que fluxo não aprovado vai à fila do criador.
  - Saídas com texto do modelo de Shorts ou do YouTube (`propostas_short`, `calendario`, `listar_decisoes`) levam `AVISO_DADOS`.
- Contexto do ciclo (`_mensagens`, tipos ≠ conversa) ganha `"decisoes_pendentes"` (id, tipo, titulo, run_id, fluxo_id, versao), `"recusas_recentes"` (com motivo) e `"uso_semana"`.
- Prompts: sistema diz as regras (fluxo aprovado publica sozinho; experimental gera e espera o criador; publicação sempre agendada ≥ 12 h; limites semanais; nunca repetir sugestão recusada; não tentar contornar recusa). Diário: sincronizar e agendar o que pode (decisões aprovadas e runs de fluxo aprovado). Semanal: plano da semana dentro do limite, com no máximo um experimento novo e promoção proposta quando o placar sustenta. Manual: segue o diário.

- [ ] **Step 1: Testes que falham**:
  - `test_ferramentas_de_plano_sem_pausa` e `test_ferramentas_de_plano_pausada` (pausada: só as três de leitura; conversa sem pausa tem as de escrita).
  - `test_ciclo_sincroniza_e_leva_contexto`: run da Mente `failed` antes da sessão → decisão criada antes da primeira chamada ao modelo; a mensagem do ciclo traz `decisoes_pendentes`, `recusas_recentes` e `uso_semana` (modelo falso que só emite o relatório).
  - `test_agendar_pela_ferramenta_grava_passo_de_recusa`: modelo falso chama `agendar_publicacao` numa run experimental → passo com `requer_aprovacao` no log da sessão.
- [ ] **Step 2: Rodar e ver falhar.**
- [ ] **Step 3: Implementar** e atualizar os prompts.
- [ ] **Step 4: Rodar** `uv run pytest tests/services -k mente -q` → PASS.
- [ ] **Step 5: Commit** — `feat(mente-canal): ferramentas de geração, publicação e decisão no ciclo e na conversa`.

### Task 5: API

**Files:**
- Create: `src/forge/api/routes/mente_canal_plano.py` (prefixo `/api/canais/{canal}/mente`, toda rota sob `exigir_canal`), registro em `src/forge/api/app.py`
- Modify: `src/forge/api/routes/mente_canal.py` (GET do estado ganha `uso_semana` e `decisoes_pendentes: int`)
- Modify: `src/forge/services/board_criativo.py` (`fluxos_compativeis` ganha `estado`), `src/forge/api/routes/runs.py` (`GET /fluxos-geracao` ganha `estado` quando há canal), `src/forge/services/episodios_board.py` (episódio ganha `origem`)
- Test: `tests/api/test_mente_canal_plano.py`

**Interfaces:**
- `GET /decisoes?estado=` → sincroniza e lista `{"decisoes": [...], "pendentes": int}`.
- `POST /decisoes/{id}/aprovar|recusar|dispensar` com `{"motivo": str | null}` → 200 com a decisão; 404 `decisao_desconhecida`; 409 `decisao_invalida`; 422 motivo.
- `GET /calendario` → `plano.calendario()` + `"uso_semana"`.
- `POST /calendario/{run_id}/cancelar` → 200 com o calendário; 404 run de outro canal; 409 `sem_agendamento`; 409 `reconectar` (`YouTubeAuthError`/`YouTubeSessaoExpirada`/`CanalDesconhecido`); 429 `cota_youtube`. Executor de cancelamento: `getattr(app.state, "executores_mente", None)` ou `executores_reais(db, settings, canal, conta_atual)`.

- [ ] **Step 1: Testes que falham** — lista com pendentes depois de sincronizar; recusar sem motivo 422; aprovar promoção muda o estado da versão e grava os dois eventos com a conta; resolver duas vezes 409; decisão de outro canal 404; cancelar com executor falso 200 e com `YouTubeAuthError` 409 `reconectar`; estado traz `uso_semana`; `GET /fluxos-geracao` e o Board trazem `estado`; episódio da Mente traz `origem="mente"`.
- [ ] **Step 2: Rodar e ver falhar.**
- [ ] **Step 3: Implementar**; `uv run pytest tests/api -q` → PASS.
- [ ] **Step 4: Commit** — `feat(mente-canal): rotas da fila de decisões e do calendário`.

### Task 6: Painel

**Files:**
- Create: `web/lib/mente-plano.ts`, `web/components/mente-decisoes.tsx`, `web/components/mente-calendario.tsx` e os testes `*.test.tsx`
- Modify: `web/components/mente.tsx` (abas na ordem da spec: Visão geral, Decisões, Calendário, Experimentos, Estudos, Log; Visão geral ganha "Precisa de você" com o número de pendentes e atalho para Decisões, "Próximos 7 dias", placar compacto dos experimentos e uso da semana vs limite), `web/components/board-criativo.tsx` e `web/components/new-video-form.tsx` (estado ao lado do nome do fluxo; episódio da Mente com rótulo "pela Mente"), `web/app/globals.css`

**Interfaces:**
- Decisões: lista de pendentes com tipo, título, fluxo/versão/estado, data e o que a Mente argumentou; `video` linka para a página da run; `promocao` mostra os números do placar (amostra, razão D+7/D+28, confiança máxima); recusar abre campo de motivo obrigatório; `run_reprovada` tem "Dispensar". Histórico das resolvidas abaixo (com quem decidiu e motivo). Erro da API aparece no item, sem perder o que foi digitado.
- Calendário: três listas (Agendados, Em produção, Prontos); agendado mostra data local, formato, fluxo com estado, origem; "Cancelar agendamento" pede confirmação e mostra o erro (`reconectar`, `cota_youtube`) em pt-BR.
- Mesma acessibilidade das abas existentes (roles `tab`/`tabpanel`, setas); textos pt-BR.

- [ ] **Step 1: Testes que falham** (Vitest, fetch falso): aba Decisões lista e recusa exige motivo; aprovar chama a rota certa; Calendário cancela com confirmação; Visão geral mostra pendentes e uso da semana; Board/formulário mostram estado do fluxo.
- [ ] **Step 2: Rodar e ver falhar** — `cd web && npx vitest run components/mente-decisoes.test.tsx`.
- [ ] **Step 3: Implementar**; `cd web && npx vitest run && npx tsc --noEmit` → PASS.
- [ ] **Step 4: Commit** — `feat(studio): abas Decisões e Calendário da Mente e estado do fluxo no Board`.

### Task 7: Documentação

**Files:**
- Modify: `CLAUDE.md` (seção "Mente do canal, Fase 4: Plano e execução", no estilo das Fases 2 e 3: regras, tabelas v14, ferramentas, rotas, painel, rulings que alguém precisa saber para mexer)
- Modify: `docs/superpowers/specs/2026-11-26-mente-do-canal-design.md` (Fase 4 marcada como entregue, apontando para este plano)

- [ ] **Step 1: Escrever** e conferir cada nome citado contra o código (`grep`).
- [ ] **Step 2: Commit** — `docs(mente-canal): fase 4, plano e execução`.
