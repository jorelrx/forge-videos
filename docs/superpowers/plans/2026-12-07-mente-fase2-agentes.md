# Mente — Fase 2: Agentes e fila — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Trocar o ciclo único da Mente por cinco agentes (Produtor, Shorts, Estudos, Experimentos, Analista), cada um com meta, ferramentas, contexto, orçamento, horário e regra de término próprios, rodando um por vez por canal numa fila que também recebe a conversa e o pedido de vídeo do criador.

**Architecture:** Cada agente é um tipo de sessão. A sessão nasce `na_fila` (modelo e preço gravados ali) e só uma passa a `em_andamento` por canal, pelo mesmo índice único de hoje. A promoção `na_fila → em_andamento` é um passo transacional único no repositório, que também expira o que venceu (dia local trocado, Mente pausada, agente desligado). `executar_sessao` promove antes de rodar; `drenar` roda a fila de um canal até esvaziar; um `ExecutorFilaMente` (thread ligada por `criar_app`) mantém no máximo uma thread de dreno por canal. O agendador só enfileira, com uma marca diária por agente. Contexto, lista de ferramentas, tetos e regra de término saem de um módulo novo por tipo de sessão.

**Tech Stack:** Python 3.13, pydantic v2, SQLite (`Database`, migrações em `repositories/migrations.py`), LangGraph (`agents/mente_canal.py`), FastAPI (`BackgroundTasks`), `threading`, pytest; painel Next.js + vitest.

**Spec:** [docs/superpowers/specs/2026-12-07-mente-agentes-variedade-design.md](../specs/2026-12-07-mente-agentes-variedade-design.md), seção "Fase 2: Agentes e fila". Depende do plano da Fase 1 ([2026-12-07-mente-fase1-variedade.md](2026-12-07-mente-fase1-variedade.md)), já na branch.

## Global Constraints

- Prefixo `mente_canal` em tabelas, módulos e variáveis novos.
- A Fase 1 ocupa a v22; a migração desta fase é a **v23** (`LATEST_SCHEMA_VERSION = 23`, `_upgrade_v22_to_v23`), uma só.
- O índice único `idx_mente_canal_uma_ativa` (uma sessão `em_andamento` por canal) não muda.
- Sem agente coordenador; sem agentes em paralelo no mesmo canal; todos usam o modelo da Mente (`ModelosEfetivos`), preso à sessão desde a entrada na fila.
- As travas de hoje continuam por ferramenta: pausa conferida na chamada (`ESCRITA`), limites diário e semanal na transação da run, `AVISO_DADOS`, `LIMITE_SAIDA`. `FERRAMENTAS_DE_FECHO` continua valendo.
- O teto diário de custo (`mente_canal_max_custo_dia_usd`) continua um só, compartilhado, conferido antes de cada chamada.
- Nenhuma regra nova toca run sem a marca `mente_canal`. Chamada de modelo nunca roda dentro de `db.transaction(...)`.
- Testes sem rede e com modelo falso (`ModeloRoteirizado`); nenhuma thread real nos testes de rota (o dreno roda por `BackgroundTasks`, síncrono no `TestClient`).
- Logs com `structlog`, chave=valor, sem f-string; nomes de domínio e logs em português.
- Subir em produção exige o prod parado para a v23; é decisão do criador.

## Decisões deste plano (a spec deixou ao construtor)

- **Tipos de sessão novos:** `produtor`, `shorts`, `estudos`, `experimentos`, `analista` (o nome do agente é o tipo). `pedido_video` é o Produtor sob demanda (`agente_da_sessao("pedido_video") == "produtor"`). `ciclo_diario`, `ciclo_semanal`, `ciclo_manual` ficam só como tipos legíveis (`TIPOS_LEGADOS`); a partir da Task 6 nada os cria.
- **Estados novos de sessão:** `na_fila` e `expirada`. A tabela não tem `CHECK` em `estado` nem em `tipo`: a v23 não reconstrói nada.
- **Ordem da fila:** colunas novas `prioridade` (0 = conversa e pedido do criador; 1 = agente) e `ordem_fila` (inteiro crescente por canal, dado na transação que enfileira). A fila é `ORDER BY prioridade, ordem_fila`. `iniciada_em` não serve: é `NOT NULL`, pagina o Histórico e a conversa reaberta guarda o valor antigo. Na entrada, `iniciada_em = enfileirada_em`; a promoção a sobrescreve com o início real.
- **"Rodar agora" tem prioridade 1** (é agente, não conversa): espera os agentes que chegaram antes.
- **Dedupe por agente é índice, não `if`:** `idx_mente_canal_agente_unico ON mente_canal_sessoes(canal_id, tipo) WHERE estado IN ('na_fila','em_andamento') AND tipo IN (<cinco agentes>)`. A violação devolve a sessão existente. `_viola_uma_ativa` passa a exigir que a mensagem **não** cite `mente_canal_sessoes.tipo`, porque as duas violações começam por `mente_canal_sessoes.canal_id`. Conversa e pedido não têm dedupe (cada um é um pedido do criador).
- **Promoção única:** `MenteRepository.iniciar_sessao(...)` promove só a cabeça da fila, só sem outra `em_andamento`, e antes expira as cabeças vencidas. Vence, sempre na promoção (não só no reinício): sessão de prioridade 1 enfileirada em outro dia local (`dia_vencido`) ou com a Mente pausada (`mente_pausada`). Agente desligado **não** expira na promoção: "Rodar agora" de agente desligado vale (spec); só a rodada que já estava na fila no momento de desligar expira (`agente_desligado`, em `ligar_agente`). Conversa e pedido nunca expiram.
- **Um relógio só:** `enfileirar_sessao` e os `preparar_*` aceitam `agora: datetime | None = None` (padrão `datetime.now(UTC)`); o agendador passa o `agora` do tique e `executar_sessao` promove com o `agora` que recebe, para `enfileirada_em` e `hoje` nunca virem de relógios diferentes.
- **`expirada` é fechada por `_expirar(conn, sessao_id, codigo)`**, não por `fechar_sessao` (que só fecha `em_andamento`); não gera marco na linha do tempo (`marco_sessao_mente` devolve `None` para estados fora de `_SESSAO_POR_ESTADO`), mas fica no Histórico com o código.
- **Pausar expira na hora** os agentes na fila, na mesma transação do evento `pausar`; desligar um agente expira a rodada dele na fila, na transação do evento. A sessão em andamento segue as regras de hoje.
- **`reabrir_conversa`:** conversa `em_andamento` continua 409 `mente_ocupada` (o painel já trava o envio); conversa `na_fila` só ganha a mensagem; conversa fechada volta `na_fila` com prioridade 0 e `ordem_fila` nova.
- **Executor:** `ExecutorFilaMente` (thread daemon criada por `criar_app` sempre, mesmo com `FORGE_MENTE_CANAL_AGENDADOR=false`, guardada em `app.state.fila_mente`) mantém **uma thread de dreno por canal**: conversa de um canal não espera agente de outro. Rede de segurança: a cada 30 s acorda os canais com fila. As rotas acordam o executor quando ele existe; sem ele (testes, `create_app` puro) põem `drenar` numa `BackgroundTask`, passando `modelo_mente`, `leitores_mente` e `executores_mente` do `app.state` como hoje.
- **`preparar_*` continuam devolvendo o `sessao_id`**; a posição vem de `repo.lugar_na_fila`. Assim, os testes que chamam `preparar_*` e depois `executar_sessao` seguem válidos (a sessão é a cabeça e `executar_sessao` a promove).
- **Marca diária por agente:** tabela `mente_canal_agentes (canal_id, agente, ligado, ultimo_dia)`. Linha ausente = ligado e nunca rodado. A v23 semeia as cinco linhas de cada Mente existente com `ultimo_dia = ultimo_ciclo_diario`: no dia do deploy os agentes não repetem o ciclo que já rodou. A coluna `ultimo_ciclo_diario` fica, sem leitura.
- **"Rodar agora" não marca o dia:** a marca é só do agendador. O Produtor agendado depois de um "Rodar agora" que já gerou o vídeo encontra a meta cumprida e termina `concluida`; o Analista rodado à mão emite um segundo relatório no dia (o painel mostra o último).
- **Dia do Experimentos:** reusa `FORGE_MENTE_CANAL_DIA_CICLO_SEMANAL` (padrão 6, domingo). Sem variável nova; o `.env` atual continua valendo.
- **Horário por agente:** `mente_canal_horas_agentes: dict[Agente, int] = {}` (JSON no `.env`); agente fora do dicionário usa `mente_canal_hora_ciclo`.
- **Tetos por agente** (`TETOS_PADRAO`, ferramentas / tokens / US$): produtor 25 / 200 000 / 0,80; shorts 10 / 60 000 / 0,25; estudos 25 / 150 000 / 0,60; experimentos 15 / 120 000 / 0,50; analista 15 / 120 000 / 0,60. Dia comum soma US$ 2,25, dia do Experimentos US$ 2,75, abaixo do teto diário padrão (US$ 5,00), com folga para pedidos e conversas. Sobrescrita por `mente_canal_tetos_agentes: dict[Agente, TetosParciais] = {}` (JSON). `pedido_video` usa os tetos do Produtor. `mente_canal_max_ferramentas`, `_max_tokens` e `_max_custo_ciclo_usd` passam a valer só para a conversa (e para sessões legadas). `mente_canal_max_cota_ciclo` vale para todo tipo.
- **Fatia do Estudos:** `mente_canal_fatia_videos = 2`, `mente_canal_fatia_outlier = 2.0`; canal da lista volta a ser devido 7 dias depois do último estudo (`DIAS_REESTUDO = 7`).
- **Trabalho do Shorts:** origens são os longos da Mente `completed` dos últimos 14 dias (`DIAS_ORIGEM_SHORT = 14`); meta de um Short derivado por dia local.
- **Resultado curto:** coluna `resultado` (até 300 caracteres), gravada por `fechar_sessao` a partir da última mensagem `mente` da sessão; sem mensagem fica nula.
- **Notas por agente:** o autor é o tipo da sessão da nota (`JOIN` em `mente_canal_sessoes`), sem coluna nova. Cada agente lê as próprias e as legadas (sessão `ciclo_*` ou nota sem sessão); Analista e conversa leem todas.
- **`agendar_publicacao`** fica no conjunto do tipo `produtor`, agendado ou "Rodar agora"; só `pedido_video` não o tem (`PEDIDO_VIDEO` de hoje, sem mudança). A regra de término não o olha.
- **Relatório exatamente uma vez:** `emitir_relatorio` recusa a segunda chamada da sessão com `relatorio_ja_emitido`, e só o Analista o recebe.
- **`POST /ciclos` fica** por compatibilidade: enfileira, em ordem, os agentes ligados do dia (Experimentos só no dia dele), como "Rodar agora", e devolve `{sessao_id: <primeiro>, sessoes: [...]}`. O painel deixa de chamá-lo.
- **Conversa** não muda de poderes: sem lista de ferramentas por tipo, com os tetos globais e o contexto de hoje.
- **Pedido com a Mente pausada depois de enfileirado:** não expira; ao rodar, o loop o fecha `pausada` antes da primeira chamada, como hoje.

## Review Focus

1. **Duas abas clicam "Rodar agora" no mesmo agente, ou o tique e o clique chegam juntos:** uma rodada só e as duas respostas trazem o mesmo `sessao_id`. Testes na Task 2 (`test_enfileirar_mesmo_agente_devolve_a_existente`) e na Task 6 (`test_rodar_agora_duas_vezes_devolve_a_mesma`).
2. **Agente enfileirado antes da meia-noite e promovido depois, sem reinício** (fila presa atrás de uma sessão longa): expira `dia_vencido` e a próxima da fila roda. Teste na Task 2.
3. **Pausa com dois agentes e uma conversa na fila:** os agentes expiram na hora (`mente_pausada`) e a conversa roda. Testes nas Tasks 2 e 3.
4. **Execução que levanta (bug, não desfecho) ou deixa a sessão `em_andamento`:** `drenar` registra, passa à próxima e nunca entra em laço com a mesma sessão. Teste na Task 3.
5. **Subida com uma sessão legada `ciclo_diario` em andamento e uma conversa na fila:** a legada vira `falhou`/`interrompida`, a conversa roda ao ligar o executor, e o Histórico mostra "Ciclo diário". Testes na Task 3 e na Task 8.

---

### Task 1: Domínio dos agentes e configuração

**Files:**
- Create: `src/forge/domain/mente_canal_agentes.py`
- Modify: `src/forge/domain/mente_canal.py` (`TipoSessao`, `EstadoSessao`, `AcaoEvento`), `src/forge/infrastructure/config.py` (bloco `mente_canal_*`)
- Test: `tests/domain/test_mente_canal_agentes.py`

**Interfaces:**
- Produces:
  - `TipoSessao` ganha `"produtor", "shorts", "estudos", "experimentos", "analista"`; `EstadoSessao` ganha `"na_fila", "expirada"`; `AcaoEvento` ganha `"agente_ligado", "agente_desligado"`.
  - `Agente = Literal["produtor", "shorts", "estudos", "experimentos", "analista"]`; `AGENTES: tuple[Agente, ...]` nessa ordem (é a ordem do dia).
  - `ROTULO_AGENTE: dict[Agente, str]` = Produtor, Shorts, Estudos, Experimentos, Analista.
  - `TIPOS_LEGADOS = frozenset({"ciclo_diario", "ciclo_semanal", "ciclo_manual"})`.
  - `agente_da_sessao(tipo: str) -> Agente | None` (`pedido_video` → `"produtor"`; conversa e legados → `None`).
  - `prioridade_da_sessao(tipo: str) -> int` (0 para `conversa` e `pedido_video`, 1 para o resto).
  - `agentes_do_dia(dia: date, *, dia_experimentos: int) -> tuple[Agente, ...]` (Experimentos só quando `dia.weekday() == dia_experimentos`).
  - `@dataclass(frozen=True) TetosAgente(max_ferramentas: int, max_tokens: int, max_custo_usd: float)`; `TETOS_PADRAO: dict[Agente, TetosAgente]` com os valores das Decisões.
  - `class TetosParciais(BaseModel)`: os três campos opcionais, `extra="forbid"`.
  - `tetos_da_sessao(tipo: str, settings) -> TetosAgente`: agente (e pedido) = padrão sobreposto por `settings.mente_canal_tetos_agentes`; conversa e legados = os três `mente_canal_max_*` globais.
  - `Settings`: `mente_canal_tetos_agentes: dict[Agente, TetosParciais] = {}`, `mente_canal_horas_agentes: dict[Agente, Annotated[int, Field(ge=0, le=23)]] = {}`, `mente_canal_fatia_videos: int = Field(2, ge=1)`, `mente_canal_fatia_outlier: float = Field(2.0, gt=0)`.

- [ ] **Step 1: Write the failing tests**

```python
def test_ordem_do_dia_e_experimentos_so_no_dia():
    domingo, segunda = date(2026, 12, 6), date(2026, 12, 7)
    assert agentes_do_dia(domingo, dia_experimentos=6) == ("produtor", "shorts", "estudos", "experimentos", "analista")
    assert agentes_do_dia(segunda, dia_experimentos=6) == ("produtor", "shorts", "estudos", "analista")

def test_pedido_e_do_produtor_e_conversa_de_ninguem():
    assert agente_da_sessao("pedido_video") == "produtor"
    assert agente_da_sessao("conversa") is None and agente_da_sessao("ciclo_diario") is None

def test_prioridade_do_criador_vem_antes():
    assert prioridade_da_sessao("conversa") == prioridade_da_sessao("pedido_video") == 0
    assert prioridade_da_sessao("analista") == 1

def test_tetos_padrao_cabem_no_teto_diario():
    s = Settings(_env_file=None)
    soma = sum(TETOS_PADRAO[a].max_custo_usd for a in AGENTES)
    assert soma == pytest.approx(2.75) and soma < s.mente_canal_max_custo_dia_usd

def test_tetos_sobrescritos_por_agente_e_conversa_global():
    s = Settings(_env_file=None, mente_canal_tetos_agentes={"produtor": {"max_tokens": 250_000}})
    assert tetos_da_sessao("produtor", s) == TetosAgente(25, 250_000, 0.80)
    assert tetos_da_sessao("pedido_video", s).max_tokens == 250_000
    assert tetos_da_sessao("conversa", s) == TetosAgente(s.mente_canal_max_ferramentas, s.mente_canal_max_tokens,
                                                         s.mente_canal_max_custo_ciclo_usd)

def test_tetos_de_agente_desconhecido_recusados():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, mente_canal_tetos_agentes={"coordenador": {"max_tokens": 1}})
```

- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/domain/test_mente_canal_agentes.py -v` → FAIL (`ModuleNotFoundError`).
- [ ] **Step 3: Implement** o módulo (sem I/O) e os campos de `Settings`, com um comentário de uma linha no grupo ("agentes da Mente: tetos, horários e fatia do Estudos").
- [ ] **Step 4: Run to verify they pass** — mesmo comando → PASS; `uv run pytest tests/domain -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): dominio dos agentes, tetos e configuracao"`.

---

### Task 2: Migração v23 e repositório da fila

**Files:**
- Modify: `src/forge/repositories/migrations.py` (v23), `src/forge/repositories/mente_canal.py`
- Test: `tests/repositories/test_mente_canal.py`, `tests/repositories/test_migrations.py`

**Interfaces:**
- Consumes: `prioridade_da_sessao`, `agente_da_sessao`, `AGENTES`, `TIPOS_LEGADOS` (Task 1).
- Produces (v23):
  - `mente_canal_sessoes` + `enfileirada_em TEXT`, `prioridade INTEGER NOT NULL DEFAULT 1`, `ordem_fila INTEGER`, `resultado TEXT`; índice `idx_mente_canal_sessoes_fila (canal_id, estado, prioridade, ordem_fila)`; índice único parcial `idx_mente_canal_agente_unico` (Decisões).
  - `mente_canal_agentes (canal_id TEXT NOT NULL, agente TEXT NOT NULL CHECK(agente IN (<cinco>)), ligado INTEGER NOT NULL DEFAULT 1 CHECK(ligado IN (0,1)), ultimo_dia TEXT, PRIMARY KEY (canal_id, agente))`, semeada com as cinco linhas por Mente e `ultimo_dia = ultimo_ciclo_diario`.
- Produces (`MenteRepository`, tudo aditivo; `abrir_sessao` não muda e continua servindo de atalho nos testes):
  - `enfileirar_sessao(canal, tipo, conta, modelo, *, provider=None, preco=None, agora: datetime | None = None) -> tuple[str, bool]` (id e se é nova). Insere `na_fila` com `prioridade_da_sessao(tipo)`, `ordem_fila = MAX(ordem_fila do canal) + 1`, `enfileirada_em = iniciada_em = agora`. Violação do índice de agente devolve `(id existente, False)`.
  - `iniciar_sessao(canal, sessao_id, *, hoje: date, fuso: ZoneInfo, agora: datetime) -> Literal["iniciada", "aguarda", "expirada", "ausente"]` (transação `immediate`): expira as cabeças vencidas (Decisões), devolve `"expirada"` se a própria foi expirada, `"aguarda"` se há `em_andamento` ou ela não é a cabeça, senão promove (`estado='em_andamento'`, `iniciada_em=agora`).
  - `proxima_da_fila(canal, *, hoje, fuso) -> str | None`: expira as vencidas e devolve a cabeça; `None` com fila vazia ou com sessão `em_andamento`.
  - `lugar_na_fila(canal, sessao_id) -> dict`: `{"estado", "posicao": int | None, "rodando": {"id", "tipo"} | None}` (posição 1 = próxima).
  - `fila(canal) -> dict`: `{"rodando": {"id", "tipo"} | None, "na_fila": [{"id", "tipo", "posicao"}]}`.
  - `canais_com_fila() -> list[str]`.
  - `_expirar(conn, sessao_id, codigo) -> None` (estado `expirada`, `erro_codigo`, `terminada_em`).
  - `agentes(canal) -> dict[Agente, dict]` (`{"ligado": bool, "ultimo_dia": date | None}`, linha ausente = ligado e `None`); `marcar_agente(canal, agente, dia) -> None` (UPSERT); `ligar_agente(canal, agente, ligado: bool, conta) -> None` (UPSERT, evento `agente_ligado`/`agente_desligado` com `detalhe = agente`, e ao desligar expira a rodada dele na fila com `agente_desligado`, tudo numa transação; sem Mente levanta `KeyError`).
  - `notas(canal, limite=20, *, tipos: Collection[str] | None = None, com_agente: bool = False) -> list[dict]`: com `com_agente`, cada nota traz `agente` (`agente_da_sessao` do tipo da sessão, ou `None`); com `tipos`, só notas dessas sessões **mais** as legadas (sessão de tipo em `TIPOS_LEGADOS` ou `sessao_id` nulo).
  - `sessoes_do_dia(canal, dia: date, fuso: ZoneInfo) -> list[dict]`: sessões com `enfileirada_em` (ou `iniciada_em`, para as antigas) no dia local, com `tipo`, `estado`, `erro_codigo`, `resultado`, `iniciada_em`, `terminada_em`.
  - `fechar_sessao` grava `resultado` = última mensagem `mente` da sessão, aparada e cortada em 300.
  - `_definir_pausa(..., pausada=True)` expira as sessões `na_fila` de prioridade 1 do canal com `mente_pausada`, na transação do evento.
  - `sessoes()` e `sessao()` passam a trazer as colunas novas (o `SELECT *` já traz).

- [ ] **Step 1: Write the failing tests** (relógio fixo por `monkeypatch` em `_agora`/`datetime` do módulo, como os testes de gasto do dia):
  - `test_migracao_v23_cria_fila_e_semeia_marcas` (base v22 com uma Mente de `ultimo_ciclo_diario='2026-12-07'` → cinco linhas com `ultimo_dia` igual; `LATEST_SCHEMA_VERSION == 23`).
  - `test_enfileirar_com_sessao_em_andamento_fica_na_fila` (`abrir_sessao` de outra; a nova é `na_fila`, `lugar_na_fila` = posição 1, `rodando` com o tipo da outra).
  - `test_enfileirar_mesmo_agente_devolve_a_existente` (Review Focus 1: segunda chamada devolve `(mesmo_id, False)`; também com a primeira já `em_andamento`; dois `pedido_video` seguidos criam duas).
  - `test_violacao_de_agente_nao_vira_mente_ocupada` (`_viola_uma_ativa` falso para a mensagem do índice de agente).
  - `test_criador_passa_a_frente_de_agente_nao_iniciado` (fila produtor, estudos, conversa → ordem conversa, produtor, estudos).
  - `test_iniciar_so_a_cabeca_e_so_sem_outra_em_andamento` (`"aguarda"` nos dois casos; depois `"iniciada"`).
  - `test_agente_de_ontem_expira_na_promocao` (Review Focus 2: enfileirado 23:59 local, `hoje` = dia seguinte → `expirada`/`dia_vencido`; a conversa enfileirada ontem não expira).
  - `test_pausar_expira_agentes_e_mantem_conversa` (Review Focus 3, parte do repositório).
  - `test_desligar_agente_expira_a_rodada_dele` (e grava o evento `agente_desligado` com `detalhe == "estudos"`).
  - `test_agentes_sem_linha_sao_ligados` e `test_marcar_agente_upsert`.
  - `test_notas_do_agente_incluem_legadas` (nota de `produtor`, de `estudos`, de `ciclo_diario` e sem sessão; `tipos={"produtor","pedido_video"}` → produtor + as duas legadas; sem `tipos` → todas; `com_agente=True` traz `agente`; sem ele as chaves são as de hoje, para os testes de contexto e de `ler_notas` não mudarem).
  - `test_fechar_grava_resultado_curto` (última mensagem `mente` de 500 caracteres → 300).
  - `test_canais_com_fila` e `test_sessoes_do_dia_no_fuso`.
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/repositories/test_mente_canal.py tests/repositories/test_migrations.py -v` → os novos FAIL.
- [ ] **Step 3: Implement** a v23 e os métodos, no estilo do arquivo (`_instante` para `enfileirada_em`, para a ordem do texto ser a do tempo).
- [ ] **Step 4: Run to verify they pass** — mesmo comando → PASS; `uv run pytest tests -k mente_canal -q` → PASS (nada existente mudou de comportamento).
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): fila de sessoes e marcas por agente (v23)"`.

---

### Task 3: A fila roda as sessões

**Files:**
- Create: `src/forge/services/mente_canal_fila.py`
- Modify: `src/forge/services/mente_canal.py` (`_abrir`, `preparar_*`, `executar_sessao`), `src/forge/repositories/mente_canal.py` (`reabrir_conversa`), `src/forge/services/agenda_mente_canal.py` (`AgendadorMente`), `src/forge/api/routes/mente_canal.py`, `src/forge/api/__main__.py`
- Test: `tests/services/test_mente_canal_fila.py` (novo), `tests/services/test_mente_canal.py`, `tests/services/test_agenda_mente_canal.py`, `tests/api/test_mente_canal.py`, `tests/api/test_main.py`

**Interfaces:**
- Consumes: Task 2.
- Produces:
  - `_abrir` usa `repo.enfileirar_sessao` (descarta o booleano). `preparar_ciclo`, `preparar_pedido_video` e `preparar_conversa` ganham `agora: datetime | None = None`, seguem devolvendo `str` e não levantam mais `MenteOcupada` por outra sessão em andamento.
  - `reabrir_conversa`: comportamento das Decisões.
  - `executar_sessao`: sessão `na_fila` chama `repo.iniciar_sessao(canal, sid, hoje=..., fuso=ZoneInfo(settings.mente_canal_fuso))` com o `agora` recebido; `"aguarda"` loga `mente_canal_sessao_aguarda_fila` e volta; `"expirada"`/`"ausente"` voltam; `"iniciada"` segue como hoje.
  - `drenar(db, settings, canal, *, executar=executar_sessao, agora: Callable[[], datetime] | None = None, **kw) -> list[str]` em `services/mente_canal_fila.py`: laço `proxima_da_fila` → `executar(db, settings, canal, sid, agora=agora, **kw)`; exceção vira log `mente_canal_fila_execucao_falhou` e o laço segue; a mesma `sid` devolvida duas vezes seguidas encerra o laço com log `mente_canal_fila_presa`. Nunca levanta. Devolve os ids que rodou.
  - `class ExecutorFilaMente(threading.Thread)` (daemon, nome `fila-mente-canal`): `__init__(settings, *, db, modelos=None, workflow_version=1, git_commit="scaffold", intervalo=30.0, drenar=drenar)`; `acordar(canal: str) -> None` marca o canal como pendente e cria a thread `fila-mente-<canal>` se não houver uma viva (sob `threading.Lock`); a thread drena enquanto houver pendência e, antes de sair, confere a marca de novo sob a trava (sessão enfileirada enquanto a thread terminava não espera a varredura de 30 s); `run()` acorda `canais_com_fila()` ao começar e a cada `intervalo`; `parar()`. As settings de cada dreno vêm de `modelos.settings()` quando há `modelos`.
  - `AgendadorMente.__init__(..., fila: ExecutorFilaMente | None = None)` substitui `executar=`; `_disparar` marca, prepara e chama `fila.acordar(canal)`; nenhuma sessão roda na thread do tique.
  - `criar_app`: cria e liga o `ExecutorFilaMente` (sempre), guarda em `app.state.fila_mente`, e passa `fila=` ao agendador quando ele liga. A ordem continua: `create_app` (varre órfãs) antes de qualquer thread.
  - Rotas: `_agendar` vira `_acionar_fila(request, tarefas, canal)` (Decisões). `POST /ciclos`, `/pedidos-video`, `/conversas` e `/conversas/{id}` respondem 202 com `{sessao_id, estado, posicao, rodando}` (de `lugar_na_fila`, lido antes do dreno). `GET ""` ganha `fila` (`repo.fila(canal)`); `GET /sessoes/{id}` ganha `fila: {posicao, rodando} | None` (só para `na_fila`).

- [ ] **Step 1: Write the failing tests**
  - Em `test_mente_canal_fila.py`, com `executar` falso que fecha a sessão pelo repositório:
    - `test_drenar_roda_em_ordem_e_esvazia` (conversa antes de dois agentes; ids na ordem da fila).
    - `test_drenar_segue_quando_executar_levanta` e `test_drenar_para_se_a_sessao_nao_fecha` (Review Focus 4: `executar` que não fecha → um só ciclo e o log `mente_canal_fila_presa`).
    - `test_falha_de_uma_sessao_nao_esvazia_a_fila` (com `executar_sessao` real e `ModeloRoteirizado` que levanta na primeira: a primeira fecha `falhou`, a segunda `concluida`).
    - `test_executor_um_dreno_por_canal` (`drenar` falso que bloqueia num `Event` em UC1; `acordar("UC2")` roda UC2 sem esperar; `acordar("UC1")` de novo não cria segunda thread); `test_acordar_durante_a_saida_do_dreno_nao_perde_a_sessao` (`drenar` falso que, na primeira volta, só devolve depois de o teste chamar `acordar` de novo: a segunda volta acontece sem esperar o `intervalo`).
    - `test_pausa_com_fila_mista_roda_so_a_conversa` (Review Focus 3).
    - `test_subida_varre_orfa_e_drena_a_fila` (Review Focus 5: `abrir_sessao(... "ciclo_diario")` + conversa enfileirada; `liberar_sessoes_orfas`; `ExecutorFilaMente(...).run` uma volta com `drenar` real → legada `falhou`/`interrompida`, conversa `concluida`).
  - Em `test_mente_canal.py`: `test_executar_sessao_na_fila_atras_de_outra_aguarda` (não chama o modelo; continua `na_fila`); `test_conversa_reaberta_na_fila_so_ganha_mensagem`; `test_modelo_e_preco_gravados_na_entrada_da_fila` (trocar o modelo das settings depois de enfileirar não muda o que a sessão usa).
  - Em `test_agenda_mente_canal.py`: os testes com `executar=` passam a usar uma fila falsa que registra `acordar`; `test_tique_nao_executa_sessao` (`rodar_uma_vez` volta com a sessão ainda `na_fila` e `acordar` chamado uma vez por canal).
  - Em `tests/api/test_mente_canal.py`: `test_dois_ciclos_seguidos_um_ocupado` vira `test_pedidos_com_sessao_em_andamento_entram_na_fila` (202, `estado == "na_fila"`, `posicao == 1`, `rodando == {"id": sid, "tipo": "ciclo_diario"}`; `GET` traz `fila.na_fila` com os dois); `test_rota_acorda_o_executor_quando_existe` (`app.state.fila_mente` falso: `acordar("UC1")` chamado e a sessão continua `na_fila`); `test_detalhe_da_sessao_na_fila_traz_posicao`.
  - Em `tests/api/test_main.py`: `test_fabrica_liga_o_executor_da_fila` (`app.state.fila_mente` iniciado depois da varredura; com `mente_canal_agendador=False` o executor liga e o agendador não). Os testes da fábrica trocam `entrada.ExecutorFilaMente` por um falso no padrão de `_AgendadorFalso`, para nenhuma thread real subir.
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/services/test_mente_canal_fila.py tests/services/test_mente_canal.py tests/services/test_agenda_mente_canal.py tests/api/test_mente_canal.py tests/api/test_main.py -v` → os novos FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run to verify they pass** — `uv run pytest tests -k "mente_canal or agenda or test_main" -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): sessoes passam pela fila e saem do tique do agendador"`.

---

### Task 4: O que cada agente lê (contexto, fatia do Estudos, trabalho do Shorts)

**Files:**
- Create: `src/forge/services/mente_canal_agentes.py`
- Modify: `src/forge/services/mente_canal_estudos.py` (`EstudosMente.fatia_do_dia`), `src/forge/services/mente_canal_plano.py` (`PlanoMente.trabalho_de_short`), `src/forge/services/mente_canal.py` (`_mensagens` delega o contexto)
- Test: `tests/services/test_mente_canal_agentes.py` (novo), `tests/services/test_mente_canal_estudos.py`, `tests/services/test_mente_canal_plano.py`

**Interfaces:**
- Consumes: Tasks 1–2 (`notas(tipos=)`, `sessoes_do_dia`, `agente_da_sessao`).
- Produces:
  - `EstudosMente.fatia_do_dia() -> dict`, um de: `{"tipo": "canal", "canal_id", "titulo", "estudado_em"}`; `{"tipo": "videos", "canal_id", "videos": [{"video_id", "titulo", "outlier"}]}`; `{"tipo": "nada"}`. Canal candidato: referência em `lista` nunca estudada ou estudada há `DIAS_REESTUDO` dias ou mais, a mais atrasada (nunca estudada primeiro). Vídeos candidatos: os de maior `outlier` (`>= mente_canal_fatia_outlier`) sem análise gravada, até `mente_canal_fatia_videos`, todos do canal do primeiro. Atraso do canal = agora − `estudado_em` (infinito se nunca); atraso dos vídeos = agora − o mais antigo `estudado_em` deles. Vence o mais atrasado; empate fica com o canal.
  - `PlanoMente.trabalho_de_short() -> dict` com `acao` em `"aprovar_proposta"` (com `run_id`, `tema`, `lote_id`, `propostas_pendentes`), `"gerar_lote"` (com `run_id`, `tema`) ou `"nada"` (com `motivo` em `teto_semanal`, `short_de_hoje`, `sem_longo_concluido`). Ordem: teto (`shorts_semana >= max`), Short da Mente já criado hoje (`_geracoes(short=True, desde=_inicio_do_dia())`), depois os longos da Mente `completed` dos últimos `DIAS_ORIGEM_SHORT` dias, do mais novo: lote `pronto` não desatualizado com proposta `proposta` → aprovar; sem lote nenhum → gerar; lote `gerando` → pula.
  - `contexto_da_sessao(tipo, *, repo, estudos_repo, canal, sessao_id, hoje, fuso, experimentos, plano, estudos, agora) -> dict`, com os blocos desta tabela (os legados recebem o contexto de hoje, sem mudança):

| bloco | produtor | pedido_video | shorts | estudos | experimentos | analista |
|---|---|---|---|---|---|---|
| `hoje`, `notas` (próprias; analista: todas) | x | x | x | x | x | x |
| `ultimo_relatorio` | x | x | | | | x |
| `licoes` (20) | x | x | | x | x | |
| `referencias` (lista) | | | | x | | |
| `experimentos`, `rebaixamentos_recentes` | | | | | x | x (só `experimentos`) |
| `decisoes_pendentes`, `recusas_recentes`, `uso_semana` | x | x | x | | | x |
| `coleta_aberta` | x | x | | x | | |
| `fatia` (`fatia_do_dia`) | | | | x | | |
| `trabalho_de_short` | | | x | | | |
| `resultados_do_dia`, `dia_de_experimentos` | | | | | | x |
| `pedido` | | x | | | | |

  - `resultados_do_dia(repo, canal, hoje, fuso, *, exceto: str) -> list[dict]`: das `sessoes_do_dia`, as de agente e de pedido (`agente`, `tipo`, `estado`, `erro_codigo`, `resultado`, `terminada_em`), sem a sessão `exceto`.
  - `_mensagens` passa a montar `contexto_da_sessao(...)`; nada mais muda nele nesta task.

- [ ] **Step 1: Write the failing tests**
  - `test_fatia_canal_nunca_estudado_vence`, `test_fatia_canal_estudado_ha_3_dias_nao_e_devido`, `test_fatia_videos_quando_mais_atrasados_que_o_canal` (dois vídeos de outlier 3,1 e 2,4 sem análise; terceiro de 1,5 fica fora), `test_fatia_nada_sem_lista_nem_outlier` — em `test_mente_canal_estudos.py`.
  - `test_trabalho_de_short_nada_no_teto`, `test_trabalho_de_short_nada_com_short_de_hoje`, `test_trabalho_de_short_aprova_lote_pronto`, `test_trabalho_de_short_gera_lote_para_longo_sem_lote`, `test_trabalho_de_short_ignora_run_do_criador_e_longo_antigo` — em `test_mente_canal_plano.py`, montando runs como `_run` do arquivo.
  - Em `test_mente_canal_agentes.py`: `test_produtor_nao_recebe_experimentos_nem_referencias`, `test_shorts_nao_recebe_licoes`, `test_estudos_recebe_fatia`, `test_analista_recebe_resultados_do_dia_e_todas_as_notas` (resultado do Produtor do dia presente; a própria sessão ausente), `test_pedido_recebe_o_tema`, `test_tipo_legado_recebe_o_contexto_antigo` (as mesmas chaves que `_mensagens` montava antes).
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/services/test_mente_canal_agentes.py tests/services/test_mente_canal_estudos.py tests/services/test_mente_canal_plano.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run to verify they pass** — `uv run pytest tests -k mente_canal -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): contexto por agente, fatia do Estudos e trabalho do Shorts"`.

---

### Task 5: Sessões de agente (prompt, ferramentas, orçamento e término)

**Files:**
- Create: `src/forge/prompts/mente_canal_agente_produtor.md`, `mente_canal_agente_shorts.md`, `mente_canal_agente_estudos.md`, `mente_canal_agente_experimentos.md`, `mente_canal_agente_analista.md`
- Modify: `src/forge/services/mente_canal_agentes.py`, `src/forge/services/mente_canal.py` (`preparar_agente`, `PROMPT_SESSAO`, `_executar`), `src/forge/services/mente_canal_ferramentas.py` (conjuntos por tipo, `ler_notas`, `emitir_relatorio`), `src/forge/prompts/mente_canal_sistema.md`, `src/forge/domain/atividade.py` (`ROTULO_SESSAO`)
- Test: `tests/services/test_mente_canal_agentes.py`, `tests/services/test_mente_canal_ferramentas.py`, `tests/services/test_mente_canal.py`, `tests/domain/test_atividade_marcos.py`

**Interfaces:**
- Consumes: Tasks 1–4.
- Produces:
  - `preparar_agente(repo, settings, canal, agente: Agente, conta: str | None, *, agora: datetime | None = None) -> str`: exige ativa e não pausada (ligado ou não), enfileira (dedupe pelo índice).
  - `PROMPT_SESSAO: dict[str, str]` (substitui `PROMPT_CICLO`): os cinco agentes → `mente_canal_agente_<agente>`, `pedido_video` → `mente_canal_pedido_video`, e os três legados como hoje (saem na Task 6).
  - Em `mente_canal_ferramentas.py`: `LEITURAS_CANAL = frozenset({"resumo_canal", "listar_videos", "detalhe_video", "listar_execucoes", "publicacoes_agendadas", "listar_fluxos", "estado_board", "ler_notas", "linha_do_tempo", "listar_decisoes", "calendario"})` e `FERRAMENTAS_AGENTE: dict[Agente, frozenset[str]]`:
    - `produtor` = `PEDIDO_VIDEO | {"agendar_publicacao"}` (`PEDIDO_VIDEO` não muda);
    - `shorts` = `LEITURAS_CANAL | {"propostas_short", "aprovar_short", "gerar_shorts_derivados", "gravar_nota"}`;
    - `estudos` = `LEITURAS_CANAL | {"listar_referencias", "listar_estudos", "estudar_canal", "estudar_video", "buscar_videos", "buscar_canais", "ler_comentarios", "registrar_analise", "registrar_licao", "gravar_nota"}`;
    - `experimentos` = `LEITURAS_CANAL | {"atualizar_placar", "placar_experimentos", "analise_fluxos", "criar_fluxo", "propor_promocao", "gravar_nota"}`;
    - `analista` = `LEITURAS_CANAL | {"atualizar_placar", "placar_experimentos", "gravar_nota", "emitir_relatorio"}`.
  - `ferramentas_do_tipo(tipo: str) -> frozenset[str] | None` (`None` = sem filtro: conversa e legados); `montar_ferramentas` filtra por ela no lugar do teste de `pedido_video`.
  - `ler_notas` e o bloco `notas` do contexto leem com `tipos` do agente da sessão (Produtor: `{"produtor", "pedido_video"}`) e `com_agente=True`; Analista, conversa e legados leem todas. Atualizar as igualdades de notas em `tests/services/test_mente_canal.py:153` e `test_mente_canal_ferramentas.py:258` se a forma mudar.
  - `emitir_relatorio` recusa `relatorio_ja_emitido` quando `repo.ultimo_relatorio(canal)["sessao_id"] == sessao_id`.
  - `_executar` monta `LimitesOrcamento` com `tetos_da_sessao(tipo, settings)` (cota e custo do dia como hoje).
  - `regra_de_termino(tipo, *, repo, canal, sessao_id, plano, estudos) -> tuple[EstadoSessao, str, str] | None` em `mente_canal_agentes.py`, aplicada por `_executar` só quando o loop terminou `concluida`:
    - `produtor`: `plano.video_do_dia_pendente()` → `("falhou", "sem_video_do_dia", ... + causa)`;
    - `shorts`: nenhum passo `ok` de `aprovar_short`/`gerar_shorts_derivados` e `trabalho_de_short()["acao"] != "nada"` → `sem_short` + causa;
    - `estudos`: nenhum passo `ok` de `estudar_canal`/`registrar_analise` e `fatia_do_dia()["tipo"] != "nada"` → `sem_estudo` + causa;
    - `experimentos`: nenhum passo `ok` de `placar_experimentos` → `sem_placar`;
    - `analista`: sem relatório desta sessão → `sem_relatorio`;
    - legados: as regras de hoje (relatório; vídeo do dia em `ciclo_diario`/`ciclo_semanal`); `pedido_video` e `conversa`: `None`.
  - `_causa_da_falta(repo, canal, sessao_id, ferramentas: frozenset[str], codigos: frozenset[str] | None) -> str` generaliza `_causa_da_falta_de_video` (o último passo dessas ferramentas recusado; `codigos=None` aceita qualquer código). Produtor usa `CAUSAS_DA_FALTA_DE_VIDEO`.
  - `TIPOS_COM_VIDEO_DO_DIA = frozenset({"produtor", "ciclo_diario", "ciclo_semanal"})`.
  - `ROTULO_SESSAO` ganha `ROTULO_AGENTE` (marco "Produtor concluído", "Analista falhou").
  - Prompts: cada um diz meta, o que o contexto traz, o que é opcional e como termina, mantendo as regras de escrita do sistema. O do Produtor herda do `ciclo_diario` (já com a variedade da Fase 1): vídeo do dia obrigatório, `estado_variedade` antes da pauta, `verificar_tema` com `eixo`, `gerar_video` com `origem`; meta cumprida = termina sem gerar; agendar o que está liberado como dever secundário; sem relatório. O do Analista herda o relatório (exatamente uma vez, dizer o que cada agente fez a partir de `resultados_do_dia` sem refazer, no dia do Experimentos dizer o que mudou no placar). Estudos: só a `fatia`, registrar análise e lição do que estudou. Shorts: seguir `trabalho_de_short`, um Short por dia. Experimentos: `atualizar_placar`, ler o placar, criar fluxo e propor promoção só com lição que sustente. O sistema ganha uma linha: "Numa sessão de agente, faça só a tarefa do prompt da sessão; o resto é de outro agente."

- [ ] **Step 1: Write the failing tests**
  - `test_cada_agente_ve_so_o_conjunto_dele` (parametrizado nos cinco: `set(montar_ferramentas(...)) <= FERRAMENTAS_AGENTE[a]`, com os opcionais ligados; `emitir_relatorio` só no analista; `agendar_publicacao` no produtor e fora do pedido).
  - `test_conversa_mantem_todas_as_ferramentas` (o conjunto da conversa é o mesmo de antes desta task).
  - `test_relatorio_segunda_vez_recusado`.
  - `test_ler_notas_do_produtor_nao_traz_as_do_estudos`.
  - `test_produtor_sem_video_falha_com_causa` (último `verificar_tema` recusado `familia_repetida` → erro cita o código), `test_produtor_com_meta_cumprida_conclui`.
  - `test_shorts_sem_trabalho_conclui` e `test_shorts_com_trabalho_e_nada_feito_falha_sem_short`.
  - `test_estudos_todas_recusadas_falha_sem_estudo` (`estudar_canal` recusado `cota_busca_esgotada` → erro cita o código), `test_estudos_sem_fatia_conclui`.
  - `test_experimentos_sem_placar_falha`, `test_analista_sem_relatorio_falha`.
  - `test_agente_usa_os_proprios_tetos` (Shorts para em `ferramentas` no 10º passo).
  - `test_prompts_dos_agentes_existem_e_citam_o_termino` (cada prompt carregado; o do Produtor cita `estado_variedade` e `origem`; o do Analista cita `emitir_relatorio` e `resultados_do_dia`).
  - `test_marco_de_sessao_diz_o_agente` (em `test_atividade_marcos.py`: título "Produtor concluído").
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/services/test_mente_canal_agentes.py tests/services/test_mente_canal_ferramentas.py tests/services/test_mente_canal.py tests/domain/test_atividade_marcos.py -v` → os novos FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run to verify they pass** — `uv run pytest tests -k "mente_canal or atividade" -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): sessoes de agente com prompt, ferramentas, tetos e termino proprios"`.

---

### Task 6: Agendador por agente, "Rodar agora" e fim do ciclo antigo

**Files:**
- Modify: `src/forge/services/agenda_mente_canal.py`, `src/forge/api/routes/mente_canal.py`, `src/forge/services/mente_canal.py` (remove `preparar_ciclo` e os legados de `PROMPT_SESSAO`/`TIPOS_COM_VIDEO_DO_DIA`), `src/forge/services/mente_canal_agentes.py` (remove o ramo legado de `regra_de_termino` e de `contexto_da_sessao`), `src/forge/repositories/mente_canal.py` (remove `marcar_ciclo_diario`), `src/forge/domain/mente_canal.py` (remove `EstadoMente.ultimo_ciclo_diario`)
- Delete: `src/forge/prompts/mente_canal_ciclo_diario.md`, `mente_canal_ciclo_semanal.md`, `mente_canal_ciclo_manual.md`
- Test: `tests/services/test_agenda_mente_canal.py`, `tests/api/test_mente_canal.py`, e os testes que usavam `preparar_ciclo` ou tipos `ciclo_*` como ciclo genérico (`tests/services/test_mente_canal.py`, `test_mente_canal_ferramentas.py`, `test_mente_canal_execucao.py`, `test_mente_canal_plano.py`, `test_mente_canal_porque.py`, `test_atividades_*.py`, `tests/api/test_mente_canal_porque.py`, `tests/repositories/test_mente_canal.py`)

**Interfaces:**
- Consumes: Tasks 1–5.
- Produces:
  - `hora_do_agente(agente, settings) -> int`.
  - `agentes_devidos(mentes: list[EstadoMente], marcas: dict[str, dict[Agente, dict]], agora, *, settings, fuso) -> list[tuple[str, Agente]]`: Mente ativa e não pausada, agente ligado, `ultimo_dia != hoje`, hora local `>=` a do agente, agente em `agentes_do_dia(hoje)`; por canal, na ordem de `AGENTES`.
  - `proximo_do_agente(agente, marca: dict, estado: EstadoMente, agora, *, settings, fuso) -> datetime | None`: `None` se inativa, pausada ou desligado; senão o primeiro dia (hoje se ainda não marcado, senão amanhã) em `agentes_do_dia`, na hora do agente.
  - `AgendadorMente.rodar_uma_vez(agora) -> list[tuple[str, Agente]]`: para cada devido, `marcar_agente` **antes** de `preparar_agente` (falha não repete no dia), com as settings de `modelos.settings()`; depois um `fila.acordar(canal)` por canal com algo enfileirado. Recusas e `ValueError` só logam, como hoje.
  - Rotas novas: `POST /agentes/{agente}/rodar` (202 `{sessao_id, estado, posicao, rodando, existente}`; 409 `mente_inativa`, `mente_pausada`, `configuracao`; agente fora de `Agente` = 422) e `PUT /agentes/{agente}` (`{ligado: bool}`; 200 com o item do agente; sem Mente 404).
  - `POST /ciclos` (Decisões): `{sessao_id, sessoes, estado, posicao, rodando}`; Mente inativa ou pausada continua 409.
  - `GET ""` ganha `agentes: [{agente, ligado, proximo, rodada}]` na ordem de `AGENTES`, com `rodada` = a sessão mais recente do tipo do agente no dia local (ou na fila), `{sessao_id, estado, iniciada_em, terminada_em, resultado, erro_codigo, posicao}`, ou `None`; `proximo_ciclo` = o menor `proximo` dos agentes (nulo sem agendador, como hoje).

- [ ] **Step 1: Write the failing tests**
  - Agenda: `test_devidos_na_ordem_do_dia_e_uma_vez_por_agente`, `test_experimentos_so_no_dia_dele`, `test_agente_desligado_nao_e_agendado`, `test_hora_propria_do_agente`, `test_dia_perdido_nao_e_recuperado`, `test_marca_antes_de_preparar` (preparo que levanta não repete no dia), `test_agendador_usa_as_settings_efetivas` (a sessão enfileirada grava o modelo efetivo), `test_proximo_do_experimentos_e_o_dia_dele`.
  - API: `test_rodar_agora_enfileira_o_agente`, `test_rodar_agora_duas_vezes_devolve_a_mesma` (Review Focus 1), `test_rodar_agora_pausada_409`, `test_desligar_agente_grava_evento_e_some_do_agendamento`, `test_rodar_agora_com_agente_desligado_roda` (spec: desligado não é agendado, mas "Rodar agora" vale), `test_ciclos_enfileira_os_agentes_do_dia` (segunda-feira: quatro sessões, `tipo`s na ordem, `sessao_id` = a do Produtor), `test_estado_traz_os_agentes_com_a_rodada_de_hoje`.
  - Atualizar os testes que usavam ciclo como sessão genérica: `preparar_ciclo(..., "ciclo_manual"|"ciclo_diario")` vira `preparar_agente(..., "analista")` quando o teste olha relatório, `"produtor"` quando olha vídeo do dia, e o agente da área quando olha contexto ou ferramentas (estudos, experimentos). Os testes que criam linhas `ciclo_*` só para o Histórico, a linha do tempo ou o "por que" continuam com esses tipos (é o legado legível).
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/services/test_agenda_mente_canal.py tests/api/test_mente_canal.py -v` → os novos FAIL.
- [ ] **Step 3: Implement** e remover o que o Files lista. `grep -rn "preparar_ciclo\|ultimo_ciclo_diario\|marcar_ciclo_diario\|mente_canal_ciclo_" src` só deve achar a migração v11 e a semente da v23.
- [ ] **Step 4: Run to verify they pass** — `uv run pytest -q` (suíte inteira) → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): agendador por agente, rodar agora e fim do ciclo unico"`.

---

### Task 7: Painel — linha de estado e bloco "Agentes" em Hoje

**Files:**
- Create: `web/lib/mente-agentes.ts`, `web/lib/mente-agentes.test.ts`, `web/components/mente-agentes.tsx`, `web/components/mente-agentes.test.tsx`
- Modify: `web/lib/mente.ts`, `web/components/mente.tsx`, `web/components/mente-linha-estado.tsx`, `web/components/mente-hoje.tsx`, `web/components/mente-log.tsx` (só `ACOES`)
- Test: os dois novos, `web/components/mente.test.tsx`, `web/components/mente-hoje.test.tsx`

**Interfaces:**
- Consumes: os campos de `GET /mente` (Tasks 3 e 6) e as rotas da Task 6.
- Produces:
  - `web/lib/mente.ts`: `TipoSessao` e `EstadoSessao` com os valores novos; `Agente`; `EstadoMente.fila?: {rodando: {id: string; tipo: TipoSessao} | null; na_fila: {id: string; tipo: TipoSessao; posicao: number}[]}`; `EstadoMente.agentes?: ItemAgente[]`; `SessaoResumo.resultado?: string | null`; `SessaoDetalhe.fila?: {posicao: number; rodando: TipoSessao | null} | null`; `FontesMente.rodarAgente(canal, agente)` e `ligarAgente(canal, agente, ligado)`; `iniciarCiclo` sai.
  - `web/lib/mente-agentes.ts`: `ROTULO_AGENTE`, `rotuloSessao(tipo: TipoSessao): string` (agentes, "Pedido de vídeo", "Conversa", "Ciclo diário/semanal/manual"), `linhaDoAgente(item: ItemAgente, agora: Date): {situacao: string; detalhe: string; podeRodar: boolean}` — `concluído HH:MM` + `resultado`; `falhou HH:MM` + `textoDoErro(erro_codigo)`; `na fila (2º)` com `podeRodar=false`; `rodando` com `podeRodar=false`; sem rodada hoje e Experimentos fora do dia: o dia da semana de `proximo` ("domingo"); desligado sem rodada hoje: "desligado", com `podeRodar` verdadeiro ("Rodar agora" vale para agente desligado).
  - `MenteAgentes({canal, estado, fontes, onAbrirSessao, onMudou})`: uma linha por agente (rótulo, situação, detalhe, "Rodar agora" ou "—", interruptor `role="switch"` com `aria-label="Agendar <Agente>"`); a linha com rodada abre o Histórico dela.
  - `MenteLinhaEstado`: "Rodando: <rotuloSessao>" e "N na fila" (só com fila); "Próximo ciclo" vira "Próxima rodada".
  - `AcaoMente` ganha `agente_ligado` e `agente_desligado`, com rótulo em `ACOES` de `mente-log.tsx` ("ligou o agente", "desligou o agente", com o nome do `detalhe`); `mensagemDeErro` troca "rodar um ciclo" por "rodar um agente".
  - `MenteHoje`: `ROTULO_ANDAMENTO` usa `rotuloSessao` para qualquer tipo; a última sessão `na_fila` ou `expirada` não vira aviso de falha; textos "último ciclo" viram "última rodada".
  - `Mente`: sai "Rodar ciclo agora"; a releitura de 5 s roda com sessão em andamento **ou** fila não vazia; "Pedir vídeo" e "Perguntar à Mente" não ficam mais desligados por haver sessão em andamento.

- [ ] **Step 1: Write the failing tests**
  - `mente-agentes.test.ts`: `"linha concluída mostra hora e resultado"`, `"linha na fila mostra a posição e não deixa rodar"`, `"experimentos fora do dia mostra o dia da semana"`, `"falha usa o texto do erro"`, `"rotuloSessao cobre os tipos antigos"`.
  - `mente-agentes.test.tsx`: `"rodar agora chama a fonte do agente e relê"`, `"agente desligado ainda pode rodar agora"`, `"interruptor desliga o agente"`, `"clicar na linha abre a sessão no histórico"`.
  - `mente.test.tsx`: `"não há mais botão Rodar ciclo agora"` (substitui os que clicavam nele), `"relê enquanto há fila"`, `"pedir vídeo fica ativo com sessão em andamento"`; `mente-hoje.test.tsx`: `"mostra o bloco Agentes"` e `"última sessão expirada não vira aviso de falha"`; `mente-log.test.tsx`: `"suas ações mostram ligar e desligar agente"`.
- [ ] **Step 2: Run to verify they fail** — em `web/`: `npx vitest run lib/mente-agentes.test.ts components/mente-agentes.test.tsx components/mente.test.tsx components/mente-hoje.test.tsx` → FAIL.
- [ ] **Step 3: Implement**, seguindo as classes que a página da Mente já usa (`mente-linha-estado`, `badge`, `btn btn-sm`).
- [ ] **Step 4: Run to verify they pass** — mesmo comando → PASS; `npx tsc --noEmit` sem erro.
- [ ] **Step 5: Commit** — `git commit -m "feat(painel): agentes da Mente em Hoje e fila na linha de estado"`.

---

### Task 8: Painel — Histórico por agente; conversa e pedido na fila

**Files:**
- Modify: `web/components/mente-log.tsx`, `web/components/mente-conversa.tsx`, `web/components/mente-pedido-video.tsx`
- Test: `web/components/mente-log.test.tsx`, `web/components/mente-conversa.test.tsx`, `web/components/mente-pedido-video.test.tsx`

**Interfaces:**
- Consumes: `rotuloSessao` (Task 7), `SessaoDetalhe.fila`.
- Produces:
  - `MenteLog`: filtros "Todos os tipos", "Só Produtor", "Só Shorts", "Só Estudos", "Só Experimentos", "Só Analista", "Só pedidos de vídeo", "Só conversas", "Ciclos antigos: diários / semanais / manuais", "Suas ações"; rótulo de tipo por `rotuloSessao`; `ESTADOS` com "Na fila" e "Expirada"; `ERROS` com `dia_vencido`, `mente_pausada`, `agente_desligado`, `sem_short`, `sem_estudo`, `sem_placar`, `relatorio_ja_emitido`; sessão `na_fila` aberta é relida como a em andamento.
  - Conversa e pedido tratam `na_fila` como pendente e mostram `Na fila, atrás de <rotuloSessao(fila.rodando)>` (sem `rodando`: "Na fila, começando…") até virar `em_andamento`; `expirada` mostra `textoDoErro`.

- [ ] **Step 1: Write the failing tests**: `"filtra por agente"` (chama `fontes.sessoes(canal, "estudos")`), `"lista ciclo diário antigo com o rótulo antigo"` (Review Focus 5), `"sessão na fila mostra Na fila"`; na conversa `"pergunta na fila diz atrás de quem"` e `"passa a pensando quando começa"`; no pedido `"pedido na fila diz atrás de Produtor"`.
- [ ] **Step 2: Run to verify they fail** — em `web/`: `npx vitest run components/mente-log.test.tsx components/mente-conversa.test.tsx components/mente-pedido-video.test.tsx` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run to verify they pass** — mesmo comando → PASS; `npx vitest run` e `npx tsc --noEmit` em `web/` → sem falha.
- [ ] **Step 5: Commit** — `git commit -m "feat(painel): historico por agente e conversa e pedido na fila"`.

---

### Task 9: Documentação e verificação final

**Files:**
- Modify: `CLAUDE.md` (seções "Mente do canal": Fase 1 e Fase 4 citam ciclo diário, `ultimo_ciclo_diario`, `ciclo_manual`, `PEDIDO_VIDEO`; nova subseção "Agentes e fila"), `.env.example` (`FORGE_MENTE_CANAL_TETOS_AGENTES`, `_HORAS_AGENTES`, `_FATIA_VIDEOS`, `_FATIA_OUTLIER`, e a nota de que `FORGE_MENTE_CANAL_DIA_CICLO_SEMANAL` é o dia do Experimentos e de que `_MAX_TOKENS`/`_MAX_FERRAMENTAS`/`_MAX_CUSTO_CICLO_USD` valem só para a conversa)
- Test: suíte inteira

- [ ] **Step 1:** Escrever a subseção: os cinco agentes (meta, conjunto de ferramentas, blocos de contexto, tetos, horário, regra de término e códigos `sem_*`), pedido como Produtor sob demanda, conversa sem mudança, estados `na_fila`/`expirada`, ordem e dedupe da fila (índices), promoção e expiração, executor por canal e as rotas, agendador por agente com a semente da v23, "Rodar agora" sem marca, `POST /ciclos` de compatibilidade, notas por agente, `resultado` e o que o Analista lê, painel (linha de estado, bloco Agentes, Histórico), e o link para a spec e este plano. Corrigir as frases antigas sobre ciclo diário e semanal nas seções da Mente.
- [ ] **Step 2:** `uv run pytest -q` → todos PASS. Em `web/`: `npx vitest run` e `npx tsc --noEmit` → sem falha.
- [ ] **Step 3: Commit** — `git commit -m "docs: agentes e fila da Mente"`.

**Fora desta fase (não fazer):** quadro de indicações (Fase 3), agenda por código e saída de `agendar_publicacao` (Fase 4), modelo por agente, agentes em paralelo.
