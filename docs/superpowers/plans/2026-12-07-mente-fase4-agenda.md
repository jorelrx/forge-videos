# Mente — Fase 4: Agenda por código — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Agendar no YouTube, sem modelo e sem sessão, as runs da Mente concluídas e liberadas (fluxo aprovado ou vídeo aprovado pelo criador), um longo por dia às 18 h no fuso da Mente e os Shorts derivados na data sugerida, por um interruptor por canal que nasce desligado; `agendar_publicacao` deixa de ser ferramenta da Mente.

**Architecture:** Uma função pura (`planejar_agenda`) calcula a data de cada candidata; a prévia da tela e a varredura usam a mesma função, recalculada a cada leitura. A varredura (`AgendaMente.passo`) agenda no máximo uma run por canal e por passada, chamando o mesmo `PlanoMente.agendar_publicacao` de hoje (todas as recusas, `_TRAVA_AGENDA` e `mente_canal_publicacoes` iguais). Ela roda numa thread própria (`AgendaPublicacaoMente`) que o tique do `AgendadorMente` só acorda, de modo que nem o tique nem a fila de sessões esperam o YouTube; o envio continua na thread do `Publicador`. Tentativas e falhas ficam numa tabela nova (v25), que dá a espera de uma hora por run e as pendências de "Precisa de você".

**Tech Stack:** Python 3.13, pydantic v2, SQLite (`Database`, migrações em `repositories/migrations.py`), FastAPI, `threading`, pytest; painel Next.js + vitest.

**Spec:** [docs/superpowers/specs/2026-12-07-mente-agentes-variedade-design.md](../specs/2026-12-07-mente-agentes-variedade-design.md), seção "Fase 4: Agenda por código" e os anti-objetivos sobre a Agenda. Depende das Fases 1 a 3 ([fase1](2026-12-07-mente-fase1-variedade.md), [fase2](2026-12-07-mente-fase2-agentes.md), [fase3](2026-12-07-mente-fase3-indicacoes.md)), já na branch `feat/mente-variedade` (HEAD `94ba741`).

## Global Constraints

- Prefixo `mente_canal` em tabelas, módulos e variáveis novos.
- A Fase 3 ocupa a v24; a migração desta fase é a **v25** (`LATEST_SCHEMA_VERSION = 25`, `_upgrade_v24_to_v25`), uma só.
- A Agenda **nasce desligada** por canal; `ativar`, `pausar` e `retomar` nunca a ligam. Mente pausada (ou inativa) suspende a Agenda sem mudar o interruptor.
- Publicação é sempre agendada (`publicar_em` com fuso), nunca pública na hora; título = o **primeiro** da embalagem (`AgendarPublicacao.titulo = 1`).
- Valores da spec: `FORGE_MENTE_CANAL_HORA_PUBLICACAO` padrão **18**, no fuso `mente_canal_fuso`; um longo por dia; antecedência e limite semanal são os de hoje (`mente_canal_antecedencia_horas` 12, `mente_canal_max_publicacoes_semana` 14).
- Toda recusa de hoje vale pelo **mesmo código**: a varredura chama `PlanoMente.agendar_publicacao`; nada reimplementa as travas.
- Run sem a marca `mente_canal` nunca entra (o candidato exige a marca e `agendar_publicacao` recusa `run_de_outro_autor`).
- Credencial do dono da Mente (`EstadoMente.dono`), como nos agentes.
- O envio ao YouTube nunca roda na thread do tique nem numa thread de sessão.
- Testes sem rede: `ExecutoresMente` falsos (`Falsos` de `tests/services/test_mente_canal_plano.py`), relógio fixo; nenhuma thread real nos testes de rota.
- Logs com `structlog`, chave=valor, sem f-string; nomes de domínio e logs em português.
- Subir em produção exige o prod parado para a v25; é decisão do criador.

## Decisões deste plano (a spec deixou ao construtor)

- **Interruptor:** coluna `mentes_canal.agenda_ligada INTEGER NOT NULL DEFAULT 0 CHECK (agenda_ligada IN (0,1))`. O UPSERT de `ativar` não a lista, então reativar não a liga. `EstadoMente.agenda_ligada: bool = False`. Ligar e desligar gravam, na mesma transação, o evento `agenda_ligada` / `agenda_desligada` (`AcaoEvento` novos) com a conta; ao ligar, `detalhe` = JSON `{"previa": [run_id, ...]}` (a lista que a tela mostrou, recalculada na rota). Pedir o valor que já está gravado não grava evento. Ligar é aceito com a Mente pausada (fica suspensa). Não vira marco da linha do tempo (`TIPOS` fica como está).
- **Tentativas e espera:** tabela `mente_canal_agenda_tentativas (run_id TEXT PRIMARY KEY REFERENCES runs(id), canal_id TEXT NOT NULL, titulo TEXT NOT NULL, publicar_em TEXT, tentativas INTEGER NOT NULL DEFAULT 1, tentada_em TEXT NOT NULL, codigo TEXT, mensagem TEXT)`, índice `(canal_id, tentada_em)`. Uma linha por run, regravada a cada tentativa (`tentativas + 1`). A espera é pela **tentativa**, não pela recusa: run com `tentada_em` há menos de `FORGE_MENTE_CANAL_AGENDA_ESPERA_MIN` (padrão **60**) minutos não é tentada, seja a falha síncrona (recusa) ou assíncrona (o envio falhou depois). `codigo` nulo = envio iniciado.
- **Quem entra (`candidatos`):** run do canal com a marca, `completed`, sem `publicacao.json` **ou** com `etapa == "falhou"` e sem `upload_uri` e sem `video_id`, e **liberada** por `liberada_para_publicar(estado_fluxo, estado_decisao)` (decisão `video` não recusada e, fluxo `aprovado` agora ou decisão `aprovada`). `agendar_publicacao` passa a usar o mesmo predicado (sem mudar mensagens nem ordem das recusas). O estado é relido na hora do envio pelo próprio `agendar_publicacao`: revogação entre a prévia e o envio é recusada lá. Run `falhou` **com** `upload_uri` ou `video_id` não é candidata (hoje `agendar_publicacao` a recusa `publicacao_em_andamento`, [mente_canal_plano.py:1612-1621](../../../src/forge/services/mente_canal_plano.py)): vira a pendência `retomar_envio`. Run com agendamento cancelado tem `publicacao.json` `concluida` e nunca é candidata.
- **Falha assíncrona** (`reconciliar`, no início de cada passada): linha com `codigo` nulo cuja `publicacao.json` está `falhou` ganha `codigo = codigo_da_falha(erro_codigo, com_upload)` e `mensagem = erro`. Linha com `codigo` nulo, `etapa` em `enviando`/`thumbnail`/`legenda`, que o `Publicador` compartilhado não tem `em_andamento` e com `tentada_em` além da espera (API reiniciou no meio do envio) ganha `retomar_envio`. Mapa: `youtube_auth`, `youtube_channel_unknown` → `reconectar`; `youtube_quota` → `cota_youtube`; `publication_refused` → `publicacao_recusada`; `api_desativada` → `youtube_erro`; qualquer outro → `youtube_erro`; com upload iniciado (`upload_uri` ou `video_id`) → sempre `retomar_envio`.
- **Classes de código** (`domain/mente_canal_agenda.py`): `CODIGOS_DO_CRIADOR = {"reconectar", "cota_youtube", "titulo_invalido", "publicacao_recusada", "ordem_do_short", "retomar_envio"}` vão para "Precisa de você" ("título inválido" é `titulo_invalido` e também `publicacao_recusada`, que é o que `_validar_titulo` levanta). Espera calada (só log): `limite_semanal_publicacoes`, `antecedencia_minima`, `requer_aprovacao`, `recusada_pelo_criador`, `ja_publicado`, `publicacao_em_andamento`, `run_nao_concluida`. Transitórios (log, espera de uma hora): `youtube_erro` e `erro_inesperado` (exceção fora de `RecusaRegra`).
- **Pendências** (`AgendaMente.pendencias()`): linhas com `codigo == "retomar_envio"` cuja run ainda não tem publicação `concluida` (independe do interruptor), mais, só com a Agenda ligada, as linhas com os outros `CODIGOS_DO_CRIADOR` cuja run **ainda é candidata** (revogada, recusada, publicada à mão: a pendência some). Cada uma com `run_id`, `titulo`, `codigo`, `mensagem`, `tentada_em` e `proxima_em` (`tentada_em + espera`; `None` para `retomar_envio`, que a Agenda não tenta de novo). Só banco e `publicacao.json` das linhas, sem YouTube.
- **Datas (`planejar_agenda`, pura):** longos primeiro, do mais antigo ao mais novo (`runs.created_at`, depois id); o primeiro dia local `d` com `datetime(d, hora, fuso) >= agora + antecedencia` (igualdade aceita, como em `agendar_publicacao`); pula o dia em `dias_com_longo` ou em que `cabe_no_limite_semanal(datas + já_planejadas, quando, limite)` é falso; a data escolhida entra em `dias_com_longo` e nas datas antes da próxima candidata. Depois os Shorts derivados, do mais antigo ao mais novo: a partir da `sugestao` (ou de `agora + antecedencia`, se a sugestão ficar antes), avançando de 1 em 1 dia (mesmo horário) até caber no limite. Short sem `sugestao` (longo sem `video_id`) sai com `publicar_em=None`, `motivo="video_do_longo"`; nada cabe em `HORIZONTE_DIAS = 60` dias → `motivo="sem_vaga"`. Limite `<= 0` dá `sem_vaga` em todas.
- **De onde vêm os dias e as datas:** `dias_com_longo` = dias locais de `publicar_em` futuro de **toda** run longa do canal (criador ou Mente) com `publicacao.json` `etapa != "falhou"` e sem agendamento cancelado (o mesmo critério de `calendario().agendados`), mais os longos de `mente_canal_publicacoes` (a linha é gravada antes de o envio escrever o arquivo). `datas` = `PlanoMente._datas_publicadas(exceto=<ids de todas as candidatas atuais>)`, que passa a pular a linha cuja publicação está `falhou` sem `video_id` (nada chegou ao YouTube) e as linhas das runs em `exceto` (uma candidata nunca está agendada de fato; a linha é resto de uma tentativa que falhou); `agendar_publicacao` chama com `exceto={e.run_id}` e `uso_semana` sem `exceto`. As linhas de `mente_canal_publicacoes` que entram em `dias_com_longo` passam pelo mesmo filtro, para a run refeita não ver o próprio dia antigo como ocupado. O limite semanal continua contando só publicações da Mente.
- **Shorts:** derivado = `video/origem.json` presente. `sugestao = sugerir_data(resolver_longo(...), irmaos_publicados(...), agora)`; `_irmaos` sai de `api/routes/publication.py` para `services/agenda_shorts.py` como `irmaos_publicados(shorts: ShortsRepository, run_dir: Path, origem_run_id: str) -> list[str]`, e a rota passa a chamá-la. Short da Mente sem `origem.json` não existe hoje; se aparecer, sai com `motivo="short_sem_origem"` e não é agendado.
- **Prévia = plano:** `AgendaMente.plano()` devolve os itens de `planejar_agenda` com, por item, `espera_ate` (fim da espera, se houver) e `pendencia` (código, se houver). A tela mostra isso antes de ligar; ligar não congela a lista: a varredura recalcula o plano a cada passada, então o que a tela mostrou é o que sai, salvo mudança no meio (run nova concluída, criador agendou à mão).
- **Uma por vez:** `passo()` tenta no máximo **uma** run por canal por passada — o primeiro item do plano com `publicar_em`, fora da espera — e não tenta nada no canal enquanto o último envio que a Agenda iniciou nele estiver `em_andamento` no `Publicador` compartilhado. Uma falha (recusa ou exceção) grava a tentativa e encerra a passada daquele canal; na próxima, a run falha está em espera e a seguinte é tentada.
- **Threads:** `AgendaPublicacaoMente(threading.Thread)` (daemon, nome `agenda-publicacao-mente`) espera num `Event`; `acordar()` só o marca (acordares seguidos se juntam numa passada, e duas passadas nunca correm juntas). O `AgendadorMente` a acorda no início de todo `rodar_uma_vez`, antes do retorno antecipado sem agentes devidos. `criar_app` a cria **só com `FORGE_MENTE_CANAL_AGENDADOR=true`** (é a Agenda do agendador da API; desligado, a tela diz `suspensa: "sem_agendador"`), guarda em `app.state.agenda_publicacao` e a passa ao agendador. A rota que liga a Agenda a acorda quando ela existe.
- **Publicador compartilhado:** `criar_app` garante `app.state.publicador_padrao` (o mesmo que `api/routes/publication.py::_publicador` cria sob demanda) quando `services.publicador` é `None`, e passa essa instância à Agenda; `executores_reais(..., publicador=)` já aceita. Assim o criador e a Agenda nunca sobem a mesma run em paralelo (`PublicacaoEmAndamento`) e `em_andamento` vale para os dois.
- **`_TRAVA_AGENDA` e `mente_canal_publicacoes`:** inalterados. O plano é calculado fora da trava; a autoridade continua sendo `agendar_publicacao`, que confere o limite e registra a linha (`sessao_id` nulo para a Agenda) sob a trava. Depois desta fase só a thread da Agenda chama o método, uma passada por vez; a trava é de processo (`threading.Lock`) e não cobre duas instâncias da API, que o Studio não roda.
- **Rotas** (em `api/routes/mente_canal_plano.py`, junto do calendário, sob `exigir_canal`): `GET /api/canais/{canal}/mente/agenda` → `VisaoAgenda` (abaixo); `PUT /api/canais/{canal}/mente/agenda` com `{ligada: bool}` → `VisaoAgenda` (404 sem Mente, pelo handler de `KeyError`). `GET /api/canais/{canal}/mente` ganha `agenda: {ligada, suspensa, pendencias}` (sem o plano: a página da Mente relê a cada 5 s). Nenhuma das três chama o YouTube.
  - `VisaoAgenda = {ligada, suspensa: "pausada" | "inativa" | "sem_agendador" | null, hora_publicacao, fuso, itens: [{run_id, titulo, formato, publicar_em, motivo, espera_ate, pendencia}], pendencias: [...]}`. Sem Mente: `ligada: false`, `suspensa: "inativa"`, listas vazias.
- **Ferramenta sai:** `_ferramentas_de_plano` deixa de montar `agendar_publicacao` (a conversa não tem filtro por tipo, então tirar só dos conjuntos não bastaria); sai de `ESCRITA` e de `FERRAMENTAS_AGENTE["produtor"]` (que passa a ser `PEDIDO_VIDEO`). `PlanoMente.agendar_publicacao` e `AgendarPublicacao` ficam: são o caminho da Agenda. `_NAO_SINAL` do porquê mantém o nome (sessões antigas têm esse passo).
- **Painel:** bloco "Agenda de publicação" (`MenteAgenda`) no topo da seção "Agenda" da aba Decisões e agenda, antes do `MenteCalendario`: estado, interruptor em duas etapas para ligar (a primeira mostra a prévia e "Ligar e agendar N vídeos"; a segunda grava), desligar em um clique, lista dos próximos da Agenda e pendências. Em Hoje, "Precisa de você" ganha a lista de pendências da Agenda (título com link para a run, texto do código, próxima tentativa) e a condição de exibir a seção passa a incluir `agenda.pendencias.length > 0`.

## Review Focus

1. **Dono desconectado com três runs liberadas:** cada run é tentada uma vez e espera uma hora; nenhuma passada bate no YouTube mais de uma vez por canal; as três aparecem em "Precisa de você" com `reconectar`, e depois de reconectar saem na próxima tentativa. Testes na Task 3 (`test_reconectar_tenta_cada_run_uma_vez_e_espera`) e na Task 5 (`test_estado_traz_pendencias_da_agenda`).
2. **Falha que chega depois, no `publicacao.json`** (cota no meio do envio, ou a API reiniciou com o envio `enviando`): a Agenda não sobe um segundo vídeo e mostra `retomar_envio`; falha antes de qualquer byte (sem `upload_uri`) volta a ser candidata depois da espera, com o próprio registro velho fora do limite. Testes na Task 3.
3. **O criador cancela o agendamento que a Agenda fez:** a run nunca volta à lista e o dia dela fica livre para o próximo longo. Teste na Task 3 (`test_cancelada_nunca_volta_e_libera_o_dia`).
4. **Liberação revogada entre a prévia e o envio** (fluxo rebaixado ou decisão recusada depois de ligar): o envio é recusado pelo código de hoje, nada sobe e a run sai da lista. Teste na Task 3 (`test_revogada_entre_plano_e_envio_nao_sobe`).
5. **Longo e Short derivado liberados juntos, e a fronteira das 18 h:** o Short espera o `video_id` do longo e sai na mesma data que a aba Publicação sugeriria; com `agora` às 06:00 locais o longo vai às 18:00 do mesmo dia, às 06:01 vai ao dia seguinte; no dia de troca de horário o horário local continua 18:00. Testes nas Tasks 1 e 3.

---

### Task 1: Domínio da Agenda e configuração

**Files:**
- Create: `src/forge/domain/mente_canal_agenda.py`
- Modify: `src/forge/infrastructure/config.py` (bloco `mente_canal_*`, perto de `mente_canal_antecedencia_horas`), `src/forge/domain/mente_canal.py` (`AcaoEvento`, `EstadoMente`)
- Test: `tests/domain/test_mente_canal_agenda.py`

**Interfaces:**
- Produces (puro, sem I/O):
  - `HORIZONTE_DIAS = 60`; `CODIGOS_DO_CRIADOR: frozenset[str]` (Decisões).
  - `@dataclass(frozen=True) CandidatoAgenda(run_id: str, formato: Literal["longo", "short"], criada_em: datetime, titulo: str, derivado: bool = False, sugestao: datetime | None = None)`.
  - `@dataclass(frozen=True) ItemAgenda(run_id: str, formato: str, titulo: str, publicar_em: datetime | None, motivo: str | None = None)`.
  - `planejar_agenda(candidatos: Sequence[CandidatoAgenda], *, dias_com_longo: Collection[date], datas: Sequence[datetime], agora: datetime, hora: int, fuso: ZoneInfo, antecedencia: timedelta, limite: int) -> list[ItemAgenda]` — regra das Decisões; ordena ela mesma (longos por `criada_em` e `run_id`, depois os Shorts do mesmo jeito) e devolve nessa ordem.
  - `liberada_para_publicar(estado_fluxo: str, estado_decisao: EstadoDecisao | None) -> bool`.
  - `codigo_da_falha(erro_codigo: str | None, *, com_upload: bool) -> str` (mapa das Decisões).
  - `em_espera(tentada_em: datetime | None, agora: datetime, espera: timedelta) -> bool` (`None` é falso; `agora - tentada_em < espera`).
  - `Settings`: `mente_canal_hora_publicacao: int = Field(18, ge=0, le=23)`, `mente_canal_agenda_espera_min: int = Field(60, ge=1)`.
  - `AcaoEvento` ganha `"agenda_ligada", "agenda_desligada"`; `EstadoMente` ganha `agenda_ligada: bool = False`.

- [ ] **Step 1: Write the failing tests** (`FUSO = ZoneInfo("America/Sao_Paulo")`, `ANT = timedelta(hours=12)`)

```python
def _longo(n, dia=1):
    return CandidatoAgenda(f"r{n}", "longo", datetime(2026, 12, dia, n, tzinfo=UTC), f"T{n}")

def test_longos_um_por_dia_do_mais_antigo_as_18():
    agora = datetime(2026, 12, 7, 9, 0, tzinfo=FUSO)  # 21:00 já passou da antecedência para hoje
    itens = planejar_agenda([_longo(2), _longo(1)], dias_com_longo=set(), datas=[], agora=agora,
                            hora=18, fuso=FUSO, antecedencia=ANT, limite=14)
    assert [(i.run_id, i.publicar_em) for i in itens] == [
        ("r1", datetime(2026, 12, 8, 18, tzinfo=FUSO)), ("r2", datetime(2026, 12, 9, 18, tzinfo=FUSO))]

def test_fronteira_da_antecedencia():
    kw = dict(dias_com_longo=set(), datas=[], hora=18, fuso=FUSO, antecedencia=ANT, limite=14)
    assert planejar_agenda([_longo(1)], agora=datetime(2026, 12, 7, 6, 0, tzinfo=FUSO), **kw)[0].publicar_em \
        == datetime(2026, 12, 7, 18, tzinfo=FUSO)
    assert planejar_agenda([_longo(1)], agora=datetime(2026, 12, 7, 6, 1, tzinfo=FUSO), **kw)[0].publicar_em \
        == datetime(2026, 12, 8, 18, tzinfo=FUSO)

def test_pula_dia_com_longo_e_dia_sem_vaga_no_limite():
    agora = datetime(2026, 12, 7, 0, 0, tzinfo=FUSO)
    datas = [datetime(2026, 12, 9, 10, tzinfo=FUSO)]  # limite 1: nenhuma data a menos de 7 dias dela cabe
    itens = planejar_agenda([_longo(1)], dias_com_longo={date(2026, 12, 7)}, datas=datas, agora=agora,
                            hora=18, fuso=FUSO, antecedencia=ANT, limite=1)
    assert itens[0].publicar_em == datetime(2026, 12, 16, 18, tzinfo=FUSO)

def test_limite_zero_e_horizonte_dao_sem_vaga():
    itens = planejar_agenda([_longo(1)], dias_com_longo=set(), datas=[], agora=datetime(2026, 12, 7, tzinfo=FUSO),
                            hora=18, fuso=FUSO, antecedencia=ANT, limite=0)
    assert itens[0].publicar_em is None and itens[0].motivo == "sem_vaga"

def test_short_usa_a_sugestao_e_espera_o_longo():
    sug = datetime(2026, 12, 10, 21, 0, tzinfo=UTC)
    com = CandidatoAgenda("s1", "short", datetime(2026, 12, 2, tzinfo=UTC), "S", derivado=True, sugestao=sug)
    sem = CandidatoAgenda("s2", "short", datetime(2026, 12, 3, tzinfo=UTC), "S", derivado=True)
    itens = planejar_agenda([sem, com, _longo(1)], dias_com_longo=set(), datas=[],
                            agora=datetime(2026, 12, 7, tzinfo=FUSO), hora=18, fuso=FUSO, antecedencia=ANT, limite=14)
    assert [i.run_id for i in itens] == ["r1", "s1", "s2"]
    assert itens[1].publicar_em == sug
    assert itens[2].publicar_em is None and itens[2].motivo == "video_do_longo"

def test_short_avanca_um_dia_quando_o_limite_nao_deixa():
    sug = datetime(2026, 12, 10, 21, 0, tzinfo=UTC)
    c = CandidatoAgenda("s1", "short", datetime(2026, 12, 2, tzinfo=UTC), "S", derivado=True, sugestao=sug)
    itens = planejar_agenda([c], dias_com_longo=set(), datas=[sug - timedelta(hours=1)],
                            agora=datetime(2026, 12, 7, tzinfo=FUSO), hora=18, fuso=FUSO, antecedencia=ANT, limite=1)
    assert itens[0].publicar_em == datetime(2026, 12, 17, 21, 0, tzinfo=UTC)

def test_horario_local_no_dia_de_troca_de_horario():
    ny = ZoneInfo("America/New_York")  # 14/03/2027: os relógios adiantam às 02:00
    itens = planejar_agenda([_longo(1)], dias_com_longo=set(), datas=[], agora=datetime(2027, 3, 14, 12, tzinfo=ny),
                            hora=18, fuso=ny, antecedencia=timedelta(hours=1), limite=14)
    quando = itens[0].publicar_em.astimezone(ny)
    assert (quando.date(), quando.hour) == (date(2027, 3, 14), 18) and quando.utcoffset() == timedelta(hours=-4)

def test_liberada():
    assert liberada_para_publicar("aprovado", None) and liberada_para_publicar("experimental", "aprovada")
    assert not liberada_para_publicar("experimental", "pendente")
    assert not liberada_para_publicar("aprovado", "recusada")

def test_codigo_da_falha():
    assert codigo_da_falha("youtube_auth", com_upload=False) == "reconectar"
    assert codigo_da_falha("youtube_quota", com_upload=False) == "cota_youtube"
    assert codigo_da_falha("publication_refused", com_upload=False) == "publicacao_recusada"
    assert codigo_da_falha("algo", com_upload=False) == "youtube_erro"
    assert codigo_da_falha("youtube_quota", com_upload=True) == "retomar_envio"

def test_configuracao_padrao():
    s = Settings(_env_file=None)
    assert s.mente_canal_hora_publicacao == 18 and s.mente_canal_agenda_espera_min == 60
    with pytest.raises(ValidationError):
        Settings(_env_file=None, mente_canal_hora_publicacao=24)
```

- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/domain/test_mente_canal_agenda.py -v` → FAIL (`ModuleNotFoundError`).
- [ ] **Step 3: Implement** o módulo (reusa `cabe_no_limite_semanal` de `domain/mente_canal_plano.py`), os campos de `Settings` e os `Literal`.
- [ ] **Step 4: Run to verify they pass** — mesmo comando → PASS; `uv run pytest tests/domain -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): dominio da agenda de publicacao por codigo"`.

---

### Task 2: Migração v25 e repositório da Agenda

**Files:**
- Create: `src/forge/repositories/mente_canal_agenda.py`
- Modify: `src/forge/repositories/migrations.py` (v25), `src/forge/repositories/mente_canal.py` (`_estado` lê `agenda_ligada`)
- Test: `tests/repositories/test_mente_canal_agenda.py` (novo), `tests/repositories/test_migrations.py`, `tests/repositories/test_mente_canal.py`

**Interfaces:**
- Consumes: Task 1.
- Produces (v25): coluna `mentes_canal.agenda_ligada` e tabela `mente_canal_agenda_tentativas` (Decisões).
- Produces (`AgendaRepository(db)`):
  - `ligar(canal: str, ligada: bool, conta: str, *, previa: list[str] | None = None) -> bool` — transação `immediate`; sem Mente `KeyError`; valor igual ao gravado devolve `False` sem evento; senão grava e o evento `agenda_ligada` (`detalhe = json.dumps({"previa": previa or []})`) ou `agenda_desligada` (`detalhe` nulo) pelo `_evento` de `MenteRepository` na mesma conexão.
  - `registrar_tentativa(canal: str, run_id: str, *, titulo: str, publicar_em: datetime | None, quando: datetime, codigo: str | None = None, mensagem: str | None = None) -> None` (UPSERT, `tentativas = tentativas + 1`).
  - `marcar_falha(run_id: str, codigo: str, mensagem: str | None) -> None` (só linha com `codigo` nulo; não mexe em `tentada_em`).
  - `tentativas(canal: str) -> dict[str, dict]` (por `run_id`; `tentada_em` como `datetime`).
  - `ultima_iniciada(canal: str) -> dict | None` (a linha mais recente com `codigo` nulo).

- [ ] **Step 1: Write the failing tests**
  - `test_migracao_v25_agenda_desligada` (base v24 com uma Mente → `agenda_ligada == 0`; tabela nova existe; `LATEST_SCHEMA_VERSION == 25`).
  - `test_agenda_nasce_desligada_e_reativar_nao_liga` (`ativar` → `estado().agenda_ligada is False`; `ligar(..., True)`, `pausar`, `retomar`, `ativar` de novo → continua `True` só pelo `ligar`; numa Mente nova, `ativar` duas vezes → `False`) — em `test_mente_canal.py`.
  - `test_ligar_grava_evento_com_conta_e_previa` (`ligar(C, True, "dono", previa=["r1","r2"])` → `True`; evento `agenda_ligada` com `conta_id == "dono"` e `json.loads(detalhe) == {"previa": ["r1", "r2"]}`; repetir → `False` e um evento só; `ligar(C, False, "outra")` → evento `agenda_desligada`).
  - `test_ligar_sem_mente_keyerror`.
  - `test_tentativa_upsert_conta_e_limpa_codigo` (primeira com `codigo="reconectar"`, segunda sem código → `tentativas == 2`, `codigo is None`, `tentada_em` = a segunda).
  - `test_marcar_falha_so_na_iniciada` (linha com código não muda; linha nula ganha o código e mantém `tentada_em`).
  - `test_ultima_iniciada`.
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/repositories/test_mente_canal_agenda.py tests/repositories/test_migrations.py tests/repositories/test_mente_canal.py -v` → os novos FAIL.
- [ ] **Step 3: Implement** a v25 e o repositório, no estilo de `repositories/mente_canal_plano.py` (`_instante` para as datas).
- [ ] **Step 4: Run to verify they pass** — mesmo comando → PASS; `uv run pytest tests/repositories -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): interruptor e tentativas da agenda (v25)"`.

---

### Task 3: A varredura de um canal (`AgendaMente`)

**Files:**
- Create: `src/forge/services/mente_canal_agenda.py`
- Modify: `src/forge/services/mente_canal_plano.py` (`_datas_publicadas(exceto=())`, `agendar_publicacao` usa `liberada_para_publicar` e `exceto={e.run_id}`), `src/forge/services/agenda_shorts.py` (`irmaos_publicados`), `src/forge/api/routes/publication.py` (`_irmaos` vira chamada a `irmaos_publicados`)
- Test: `tests/services/test_mente_canal_agenda.py` (novo), `tests/services/test_mente_canal_plano.py`, `tests/api/test_publication.py` (os testes do bloco `short` seguem verdes)

**Interfaces:**
- Consumes: Tasks 1–2; `PlanoMente`, `ExecutoresMente`, `ler_estado`, `ler_origem`, `resolver_longo`, `sugerir_data`, `formato_da_run`.
- Produces:
  - `irmaos_publicados(shorts: ShortsRepository, run_dir: Path, origem_run_id: str) -> list[str]` (mesmo comportamento do `_irmaos` de hoje).
  - `PlanoMente._datas_publicadas(exceto: Collection[str] = ()) -> list[datetime]` (Decisões).
  - `class AgendaMente` em `services/mente_canal_agenda.py`: `__init__(db, settings, canal: str, *, dono: str, executores: ExecutoresMente | None = None, publicador=None, agora: Callable[[], datetime] = lambda: datetime.now(UTC))`; monta um `PlanoMente(db, settings, canal, dono=dono, sessao_id=None, executores=executores, agora=agora)`, com `executores_reais(db, settings, canal, dono, publicador=publicador)` quando `executores` é `None`.
    - `candidatos() -> list[CandidatoAgenda]` (Decisões; título = `embalagem.titulos[0].texto`, run sem embalagem fica de fora: `agendar_publicacao` a recusaria; Short derivado com `sugestao` quando há `video_id` do longo).
    - `plano() -> list[dict]`: itens de `planejar_agenda` com `espera_ate` e `pendencia`; `publicar_em` em ISO.
    - `reconciliar() -> int` (falhas assíncronas e `retomar_envio`; devolve quantas linhas mudou).
    - `passo() -> dict | None`: `reconciliar`; se `ultima_iniciada` ainda `em_andamento` no `publicador`, `None`; senão o primeiro item com data e fora da espera → `plano.agendar_publicacao(AgendarPublicacao(run_id=..., publicar_em=..., titulo=1))`; grava a tentativa (`codigo` nulo no sucesso, `RecusaRegra.codigo` na recusa, `erro_inesperado` em outra exceção, com log `mente_canal_agenda_falhou`); devolve `{run_id, publicar_em, codigo}`. Nunca levanta.
    - `pendencias(*, ligada: bool) -> list[dict]` (Decisões; `visao` e o bloco `agenda` de `GET /mente` passam o interruptor gravado).
    - `visao(*, ligada: bool, suspensa: str | None) -> dict` (`VisaoAgenda`).

- [ ] **Step 1: Write the failing tests** em `test_mente_canal_agenda.py`, reusando os helpers de `test_mente_canal_plano.py` (`_run_pronta`, `_estado_fluxo`, `Falsos`, `AGORA`, `C`, `CONTA`) com um `publicar` falso que grava `publicacao.json` (`EstadoPublicacao(etapa="enviando", titulo=..., publicar_em=...)`) e um `Publicador` falso com `em_andamento`:
  - `test_so_entram_runs_da_mente_concluidas_e_liberadas` (do criador, `failed`, experimental sem decisão, decisão `recusada`, já `concluida`, `falhou` com `upload_uri` → fora; fluxo aprovado e decisão aprovada → dentro).
  - `test_plano_e_a_previa_e_o_passo_segue_o_plano` (três longos liberados; `plano()` dá três dias seguidos às 18 h; `passo()` agenda o primeiro com `titulo` "Título 1" e a data do plano; um `passo()` seguinte com o primeiro `em_andamento` não faz nada; liberado o publicador, agenda o segundo no dia seguinte).
  - `test_dia_do_longo_do_criador_e_ocupado` (longo do criador agendado amanhã às 10 h → o da Mente vai depois de amanhã).
  - `test_reconectar_tenta_cada_run_uma_vez_e_espera` (Review Focus 1: `erro_publicar = YouTubeAuthError`; três passadas em minutos seguidos tentam r1, r2, r3, uma por passada; a quarta não chama `publicar`; com `AGORA + 61 min` tenta r1 de novo; `pendencias(ligada=True)` lista as três com `codigo == "reconectar"` e `proxima_em`).
  - `test_falha_assincrona_sem_upload_volta_depois_da_espera` (Review Focus 2: `publicacao.json` `falhou`, `erro_codigo="youtube_quota"`, sem `upload_uri` → `reconciliar` grava `cota_youtube`; dentro da espera nada; depois, nova tentativa **na mesma data de antes** (o próprio dia antigo não conta como ocupado) e, com `max_publicacoes_semana=1`, sem `limite_semanal_publicacoes` pelo registro antigo em `mente_canal_publicacoes`).
  - `test_envio_interrompido_vira_retomar_envio` (Review Focus 2: linha iniciada, `publicacao.json` `enviando` com `upload_uri`, publicador sem a run, `tentada_em` há mais de uma hora → `retomar_envio`; nenhum `publicar` novo; `pendencias(ligada=False)[0]["proxima_em"] is None`).
  - `test_cancelada_nunca_volta_e_libera_o_dia` (Review Focus 3: run agendada pela Agenda, depois `marcar_agendamento_cancelado` com `etapa="concluida"` e `video_id` → fora de `candidatos()`; o próximo longo ganha o dia dela).
  - `test_revogada_entre_plano_e_envio_nao_sobe` (Review Focus 4: plano calculado com o fluxo aprovado; `_estado_fluxo(db, "rebaixado")` antes do `passo()` → tentativa com `codigo == "requer_aprovacao"`, `falsos.publicacoes == []`, e a run sai de `candidatos()`).
  - `test_short_espera_o_longo_e_usa_a_sugestao` (Review Focus 5: longo e Short derivado liberados; antes do `video_id` do longo o Short tem `motivo == "video_do_longo"` e `passo()` não o tenta; gravado o `video_id` e o `publicar_em` do longo, o Short sai com `sugerir_data(resolver_longo(...), irmaos_publicados(...), AGORA)`).
  - `test_pendencia_some_quando_a_run_sai_da_lista` (`reconectar` gravado; `_estado_fluxo(db, "rebaixado")` → `pendencias(ligada=True) == []`; com a Agenda desligada, só `retomar_envio` aparece).
  - `test_titulo_invalido_e_ordem_do_short_sao_pendencias` (`erro_publicar = OrdemDoShortRecusada("...")` → `ordem_do_short` em `pendencias(ligada=True)`; embalagem sem títulos → `titulo_invalido`).
  - `test_excecao_inesperada_nao_trava_as_outras` (`erro_publicar = RuntimeError` → `erro_inesperado` gravado, `passo()` não levanta; na passada seguinte, a próxima run é tentada).
  - Em `test_mente_canal_plano.py`: `test_publicacao_que_falhou_sem_video_nao_conta_no_limite` (linha em `mente_canal_publicacoes` com `publicacao.json` `falhou` sem `video_id` → `uso_semana()["publicacoes_7_dias"] == 0`; com `video_id` → 1); os testes de `agendar_publicacao` e de `uso_semana` de hoje usam publicações com `video_id` e seguem como estão.
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/services/test_mente_canal_agenda.py tests/services/test_mente_canal_plano.py -v` → os novos FAIL.
- [ ] **Step 3: Implement.** Mover `_irmaos` para `irmaos_publicados` sem mudar o que a rota devolve.
- [ ] **Step 4: Run to verify they pass** — `uv run pytest tests/services/test_mente_canal_agenda.py tests/services/test_mente_canal_plano.py tests/api/test_publication.py -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): agenda agenda runs liberadas pelo codigo de hoje"`.

---

### Task 4: Thread da Agenda, tique e fábrica

**Files:**
- Modify: `src/forge/services/mente_canal_agenda.py` (`AgendaPublicacaoMente`), `src/forge/services/agenda_mente_canal.py` (`AgendadorMente`), `src/forge/api/__main__.py` (`criar_app`)
- Test: `tests/services/test_mente_canal_agenda.py`, `tests/services/test_agenda_mente_canal.py`, `tests/api/test_main.py`

**Interfaces:**
- Consumes: Task 3.
- Produces:
  - `class AgendaPublicacaoMente(threading.Thread)`: `__init__(settings, *, db: Database, publicador=None, modelos=None, executores_para: Callable[[str, str], ExecutoresMente] | None = None)`; `acordar() -> None`; `varrer(agora: datetime) -> list[dict]` (síncrona: para cada `repo.ativas()` com `agenda_ligada` e não `pausada`, `AgendaMente(..., dono=estado.dono, agora=lambda: agora).passo()`; exceção de um canal vira log `mente_canal_agenda_canal_falhou` e o laço segue); `run()` espera o evento, limpa e chama `varrer(datetime.now(UTC))`; `parar()`. Settings de cada passada vêm de `modelos.settings()` quando há `modelos`.
  - `AgendadorMente.__init__(..., agenda: AgendaPublicacaoMente | None = None)`; `rodar_uma_vez` chama `agenda.acordar()` antes de calcular os devidos (inclusive sem nenhum), com falha só logada.
  - `criar_app`: com `mente_canal_agendador`, cria a `AgendaPublicacaoMente(settings, db=..., publicador=<compartilhado>, modelos=services.modelos)`, liga, guarda em `app.state.agenda_publicacao` e a passa a `AgendadorMente(agenda=...)`; o publicador compartilhado é `services.publicador` ou um `Publicador(settings)` guardado em `app.state.publicador_padrao` (Decisões). Sem o agendador, `app.state.agenda_publicacao` não existe.

- [ ] **Step 1: Write the failing tests**
  - `test_varrer_so_canais_ligados_e_nao_pausados` (três Mentes: ligada, desligada, ligada e pausada → `passo` só na primeira, com `executores_para` chamado com `(canal, estado.dono)`, a credencial do dono e não a de quem ligou; `retomar` na terceira → a passada seguinte a inclui).
  - `test_varrer_segue_quando_um_canal_levanta` (`executores_para` que levanta no primeiro canal → o segundo ainda agenda).
  - `test_acordares_seguidos_viram_uma_passada` (`varrer` falso que bloqueia num `Event`; dois `acordar()` durante a passada → exatamente uma passada a mais depois, nunca duas ao mesmo tempo).
  - Em `test_agenda_mente_canal.py`: `test_tique_acorda_a_agenda_mesmo_sem_agentes_devidos` (agenda falsa; `rodar_uma_vez` sem Mente ativa → `acordar` chamado uma vez) e `test_tique_nao_envia_nada` (com agenda falsa que registra, nenhum `publicar` acontece na thread do tique).
  - Em `test_main.py`: `test_fabrica_liga_a_agenda_com_o_agendador` (`app.state.agenda_publicacao` ligada e a mesma passada ao agendador; o publicador dela é `app.state.publicador_padrao`) e `test_fabrica_sem_agendador_sem_agenda` (`mente_canal_agendador=False` → sem `agenda_publicacao`). `entrada.AgendaPublicacaoMente` trocada por um falso no padrão de `_AgendadorFalso`.
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/services/test_mente_canal_agenda.py tests/services/test_agenda_mente_canal.py tests/api/test_main.py -v` → os novos FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run to verify they pass** — `uv run pytest tests -k "agenda or test_main" -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): thread da agenda acordada pelo tique do agendador"`.

---

### Task 5: Rotas da Agenda e estado da Mente

**Files:**
- Modify: `src/forge/api/routes/mente_canal_plano.py`, `src/forge/api/routes/mente_canal.py` (`_corpo`)
- Test: `tests/api/test_mente_canal_plano.py`, `tests/api/test_mente_canal.py`

**Interfaces:**
- Consumes: Tasks 2–4.
- Produces:
  - `agenda_do_canal(request, canal_id) -> AgendaMente` (dono = `estado.dono`; executores de `app.state.executores_mente` quando há, como `plano_do_canal`; publicador `app.state.publicador_padrao` ou `services.publicador`).
  - `suspensa_da_agenda(estado: EstadoMente | None, settings) -> str | None` (`"inativa"` sem Mente ou inativa; `"pausada"`; `"sem_agendador"` com `mente_canal_agendador` falso; senão `None`).
  - `GET /agenda` → `VisaoAgenda`; `PUT /agenda` (`LigarAgenda(BaseModel, extra="forbid")`: `ligada: bool`) → recalcula o plano, `AgendaRepository.ligar(..., previa=[i["run_id"] for i in itens if i["publicar_em"]])`, acorda `app.state.agenda_publicacao` quando existe, devolve `VisaoAgenda`.
  - `GET /mente` ganha `agenda: {"ligada", "suspensa", "pendencias"}` (sem Mente: `{"ligada": False, "suspensa": "inativa", "pendencias": []}`); falha ao ler vira log `mente_canal_agenda_estado_falhou` e `agenda: null`.

- [ ] **Step 1: Write the failing tests**
  - `test_agenda_previa_antes_de_ligar` (duas runs liberadas → `GET /agenda` 200 com `ligada == False`, dois itens com `publicar_em` às 18 h locais em dias seguidos; nada publicado).
  - `test_ligar_grava_evento_e_acorda` (`app.state.agenda_publicacao` falso; `PUT {"ligada": true}` → 200, `ligada == True`, `acordar` chamado, evento `agenda_ligada` com a conta da sessão e `previa` com os dois ids; nenhuma publicação na requisição).
  - `test_ligar_sem_mente_404` e `test_ligar_corpo_invalido_422` (`{"ligada": "sim"}` e chave extra).
  - `test_agenda_pausada_mostra_suspensa` (Mente pausada → `suspensa == "pausada"`, `ligada` como gravado).
  - `test_estado_traz_pendencias_da_agenda` (Review Focus 1: tentativa com `reconectar` → `GET /mente` traz `agenda.pendencias[0]` com `run_id`, `titulo`, `codigo`, `mensagem`, `proxima_em`; com a run já `concluida`, lista vazia).
  - `test_estado_sem_mente_agenda_inativa`.
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/api/test_mente_canal_plano.py tests/api/test_mente_canal.py -v` → os novos FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run to verify they pass** — `uv run pytest tests/api -k mente -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): rotas da agenda e pendencias no estado"`.

---

### Task 6: `agendar_publicacao` sai da Mente

**Files:**
- Modify: `src/forge/services/mente_canal_ferramentas.py` (`_ferramentas_de_plano`, `FERRAMENTAS_AGENTE`, `ESCRITA`, comentários), `src/forge/prompts/mente_canal_agente_produtor.md` (sai a seção "Agendar", o dever secundário da linha 7 e "o que foi agendado" da regra final), `src/forge/prompts/mente_canal_sistema.md` (linha 5: "gera vídeos"; seção "Plano e execução": as três primeiras regras viram uma — "Você não agenda publicação. A Agenda de publicação, regra de código que o criador liga, agenda os vídeos liberados (fluxo aprovado ou vídeo aprovado pelo criador); vídeo de fluxo experimental ou rebaixado espera a decisão do criador na fila (`listar_decisoes`). Publicação é sempre agendada, nunca imediata."), `mente_canal_agente_estudos.md`, `_experimentos.md`, `_shorts.md` ("agendamento" passa a ser "da Agenda de publicação", não de um agente)
- Test: `tests/services/test_mente_canal_ferramentas.py`, `tests/services/test_mente_canal.py`, `tests/services/test_mente_canal_agentes.py`

**Interfaces:**
- Produces: `FERRAMENTAS_AGENTE["produtor"] == PEDIDO_VIDEO`; nenhum conjunto, nem a conversa, monta `agendar_publicacao`; `ESCRITA` sem ela. A regra de término do Produtor não muda (nunca dependeu do agendamento).

- [ ] **Step 1: Write/adjust the failing tests**
  - `test_agendar_publicacao_nao_e_ferramenta` (parametrizado em `conversa`, `pedido_video` e nos cinco agentes, com a Mente ativa e não pausada: `"agendar_publicacao" not in montar_ferramentas(...)`).
  - Ajustar: `test_mente_canal_ferramentas.py` (a lista de `ESCRITA` da linha 763, `_montar_plano` das linhas 828-833, o parametrizado da linha 934, `test_agendar_publicacao_fora_do_pedido` vira `assert FERRAMENTAS_AGENTE["produtor"] == PEDIDO_VIDEO`, a lista de nomes da linha 953); `test_mente_canal.py`: `test_agendar_pela_ferramenta_grava_passo_de_recusa` sai (a recusa é coberta pelos testes da Task 3), `test_prompts_falam_de_plano_e_execucao` passa a exigir `"agendar_publicacao" not in produtor` e `"Agenda de publicação" in sistema` (sai a asserção de "12 horas"), e a linha 1491 vira `"agendar_publicacao" not in nomes`; `test_mente_canal_agentes.py:257` tira `"agendar_publicacao"` da lista do prompt do Produtor.
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/services/test_mente_canal_ferramentas.py tests/services/test_mente_canal.py tests/services/test_mente_canal_agentes.py -v` → os novos e os ajustados FAIL.
- [ ] **Step 3: Implement.** `grep -rn "agendar_publicacao" src/forge/prompts src/forge/services/mente_canal_ferramentas.py` não acha nada.
- [ ] **Step 4: Run to verify they pass** — `uv run pytest tests -k mente_canal -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): agendar publicacao deixa de ser ferramenta dos agentes e da conversa"`.

---

### Task 7: Painel — Agenda em Decisões e agenda e pendências em Hoje

**Files:**
- Create: `web/lib/mente-agenda.ts`, `web/lib/mente-agenda.test.ts`, `web/components/mente-agenda.tsx`, `web/components/mente-agenda.test.tsx`
- Modify: `web/lib/mente.ts` (`AcaoMente`, `EstadoMente.agenda`), `web/components/mente-decisoes.tsx` (seção "Agenda"), `web/components/mente-hoje.tsx` ("Precisa de você"), `web/components/mente-log.tsx` (`ACOES`)
- Test: os dois novos, `web/components/mente-hoje.test.tsx`, `web/components/mente-decisoes.test.tsx`, `web/components/mente-log.test.tsx`

**Interfaces:**
- Consumes: as rotas e o bloco `agenda` da Task 5.
- Produces:
  - `web/lib/mente-agenda.ts`: `ItemAgenda`, `PendenciaAgenda`, `VisaoAgenda` (formas da Task 5); `fontesAgenda = { ler(canal): Promise<VisaoAgenda>; ligar(canal, ligada: boolean): Promise<VisaoAgenda> }` (`PUT` com JSON); `textoPendencia(p: PendenciaAgenda): string` — `reconectar` "Reconecte o canal ao YouTube: a Agenda não conseguiu enviar este vídeo."; `cota_youtube` "Cota do YouTube esgotada; a Agenda tenta de novo depois."; `titulo_invalido` e `publicacao_recusada` "O YouTube ou o forge recusaram o envio: {mensagem}. Publique pela aba Publicação."; `ordem_do_short` "O Short ainda não pode subir: {mensagem}"; `retomar_envio` "O envio parou no meio; retome-o na aba Publicação."; `textoItem(i: ItemAgenda): string` — data e hora locais, ou "depois que o longo subir" (`video_do_longo`), "sem vaga no limite da semana" (`sem_vaga`); `TEXTO_SUSPENSA` (`pausada` "Suspensa enquanto a Mente estiver pausada.", `inativa` "A Mente não está ativa.", `sem_agendador` "O agendador da API está desligado; nada é agendado.").
  - `EstadoMente.agenda?: { ligada: boolean; suspensa: string | null; pendencias: PendenciaAgenda[] } | null`; `AcaoMente` ganha `agenda_ligada` e `agenda_desligada`, e `ACOES` "ligou a Agenda de publicação" / "desligou a Agenda de publicação".
  - `MenteAgenda({canal, fontes = fontesAgenda})`: título "Agenda de publicação", estado ("Ligada" / "Desligada" e o texto de `suspensa`); desligada: botão "Ligar a Agenda" que mostra a prévia (lista `textoItem`, vazia: "Nada liberado para agendar agora.") com "Ligar e agendar N vídeos" (N = itens com data) e "Voltar"; ligada: botão "Desligar a Agenda" e "Próximos da Agenda"; pendências com `textoPendencia` e link `urlRunPlano`. Erro de rede com `mensagemPlano`.
  - `MenteDecisoes` renderiza `<MenteAgenda canal={canal}/>` antes de `<MenteCalendario/>` na seção "Agenda".
  - `MenteHoje`: a seção "Precisa de você" aparece também com `estado.agenda?.pendencias.length`; bloco `aria-label="Agenda de publicação"` com uma linha por pendência (título com link para a run, `textoPendencia`, "próxima tentativa HH:MM" quando há).

- [ ] **Step 1: Write the failing tests**
  - `mente-agenda.test.ts`: `"textoPendencia cobre os códigos do criador"`, `"item sem data diz o motivo"`, `"item com data usa hora local"`.
  - `mente-agenda.test.tsx`: `"ligar mostra a prévia e só grava na confirmação"` (o primeiro clique não chama `ligar`; "Ligar e agendar 2 vídeos" chama `ligar(canal, true)` uma vez), `"voltar na prévia não liga"`, `"ligada oferece desligar em um clique"`, `"pausada mostra suspensa"`, `"pendência mostra o texto e o link da run"`.
  - `mente-decisoes.test.tsx`: `"a seção Agenda traz a Agenda de publicação antes do calendário"`.
  - `mente-hoje.test.tsx`: `"pendência da Agenda abre Precisa de você sem decisões pendentes"`, `"sem pendências e sem decisões não há Precisa de você"`.
  - `mente-log.test.tsx`: `"suas ações mostram ligar e desligar a Agenda"`.
- [ ] **Step 2: Run to verify they fail** — em `web/`: `npx vitest run lib/mente-agenda.test.ts components/mente-agenda.test.tsx components/mente-decisoes.test.tsx components/mente-hoje.test.tsx components/mente-log.test.tsx` → FAIL.
- [ ] **Step 3: Implement**, com as classes da página da Mente (`panel`, `insight-section-header`, `btn btn-sm`, `mente-dec-lista`, a confirmação em duas etapas do `MenteCalendario`).
- [ ] **Step 4: Run to verify they pass** — mesmo comando → PASS; `npx vitest run` e `npx tsc --noEmit` em `web/` → sem falha.
- [ ] **Step 5: Commit** — `git commit -m "feat(painel): agenda de publicacao da Mente e pendencias em Hoje"`.

---

### Task 8: Documentação e verificação final

**Files:**
- Modify: `CLAUDE.md` (nova subseção "Mente do canal: Agenda de publicação"; na Fase 4, a regra de publicação passa a dizer que só a Agenda a chama e que `agendar_publicacao` não é mais ferramenta; a frase "agendar ... só com a Mente não pausada (inclusive em conversa)" e o dever secundário do Produtor saem; "Publicação no YouTube" cita o publicador compartilhado), `.env.example` (`FORGE_MENTE_CANAL_HORA_PUBLICACAO=18`, `FORGE_MENTE_CANAL_AGENDA_ESPERA_MIN=60`, e a nota de que `FORGE_MENTE_CANAL_AGENDADOR=false` desliga também a Agenda)
- Test: suíte inteira

- [ ] **Step 1:** Escrever a subseção: o que entra (marca, `completed`, sem upload ou `falhou` sem `upload_uri`/`video_id`, liberada pelo predicado comum), datas (`planejar_agenda`: longos às 18 h um por dia, dias com longo de qualquer origem, limite semanal só da Mente, Shorts pela `sugerir_data` depois do `video_id` do longo, `sem_vaga`, `video_do_longo`), prévia = plano recalculado, uma run por canal e passada, o `agendar_publicacao` de hoje como única porta (`_TRAVA_AGENDA`, `mente_canal_publicacoes` com `sessao_id` nulo, `_datas_publicadas` sem as falhas sem vídeo), thread acordada pelo tique e só com o agendador ligado, publicador compartilhado, interruptor v25 (nasce desligado, `ativar` não liga, eventos com a conta e a prévia, pausa suspende), tentativas e espera de 60 min, falha assíncrona e `retomar_envio`, códigos do criador em "Precisa de você", rotas e painel, e o link para a spec e este plano.
- [ ] **Step 2:** `uv run pytest -q` → todos PASS. Em `web/`: `npx vitest run` e `npx tsc --noEmit` → sem falha.
- [ ] **Step 3: Commit** — `git commit -m "docs: agenda de publicacao da Mente"`.

**Fora desta fase (não fazer):** escolha de título ou de horário por modelo, reagendar run cancelada, publicar run do criador, marco da linha do tempo para ligar e desligar a Agenda.

---

## Self-review

- **Cobertura da spec:** o que entra (Task 3, `candidatos`, com a divergência de `falhou` com upload anotada nas Decisões); título 1 (Task 3); longos às 18 h, próximo dia livre, antecedência, limite, mais antigo primeiro (Task 1); Shorts pela data sugerida só com `video_id` (Tasks 1 e 3); mesmas recusas pelo mesmo código, sempre agendado, credencial do dono (Task 3); varredura idempotente no tique, uma por vez, fora da thread do tique e das sessões (Tasks 3 e 4); interruptor por canal nascendo desligado, separado de ativar e pausar, pausa suspende, prévia antes de ligar, ligar agenda em sequência, eventos com a conta (Tasks 2, 5 e 7); falhas do criador em "Precisa de você", espera de uma hora por run, falha de uma não trava as outras (Tasks 3, 5 e 7); cancelamento do criador nunca reagendado (Task 3); `agendar_publicacao` sai dos agentes e da conversa e os prompts param de pedir (Task 6); critério de sucesso (nenhuma run liberada passa de um dia sem data) decorre da passada por minuto e da espera de uma hora.
- **Tipos:** `CandidatoAgenda`, `ItemAgenda`, `planejar_agenda`, `liberada_para_publicar`, `codigo_da_falha`, `em_espera` (Task 1) são os usados nas Tasks 3 e 5; `AgendaRepository.ligar(..., previa=)` (Task 2) é o chamado na Task 5; `AgendaPublicacaoMente.acordar/varrer` (Task 4) são os das Tasks 4 e 5.
- **Proporção:** decisões, assinaturas e testes; corpos só nas asserções do planejador, cuja regra o nome não determina.
