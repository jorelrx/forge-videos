# Analytics P2: linha do tempo do canal — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Gravar num diário próprio (`atividades`) os marcos do que o Forge Studio fez em cada canal, preencher o passado uma vez, e mostrá-los numa página "Linha do tempo" e numa ferramenta de leitura da Mente.

**Architecture:** Um construtor puro por tipo de marco em `domain/atividade.py` (título, chave, estado e detalhe saem do mesmo código ao vivo e no preenchimento do passado). `services/atividades.py` tem uma função só, `registrar`, chamada em cada ponto de escrita na conexão da própria ação, sob `SAVEPOINT`. Leitura por repositório, duas rotas `GET` e um componente cliente que consulta a cada 15 s.

**Tech Stack:** Python 3, FastAPI, SQLite (`sqlite3` em autocommit, transações manuais), pytest; Next 16.3.4, React 19.2, TypeScript estrito, Vitest 5 com jsdom.

**Spec:** `docs/superpowers/specs/2026-12-04-analytics-insights-design.md`, seção "Projeto 2: linha do tempo do canal" (e "Testes e aceite"). Tela-modelo: `docs/superpowers/specs/2026-12-04-analytics-insights/tela-linha-do-tempo.html`.

## Global Constraints

- Nomes de domínio, estados e mensagens de log em português; `structlog` com `get_logger(__name__)` e campos `chave=valor`, nunca f-string em chamada de log.
- Testes sem rede e sem modelo. Banco temporário pelas fixtures existentes (`tests/conftest.py` `db`; `tests/api/conftest.py` `services`, `client`, `autenticar`).
- O conjunto de tipos de marco é fechado e mora em `domain/atividade.py`. Tipo desconhecido levanta `ValueError` na construção do marco, nunca passa em silêncio.
- Um marco nunca derruba a ação que o gerou: `registrar` não levanta por erro de banco. Qualquer `sqlite3.Error` vira log `atividade_nao_registrada` (com `chave` e `erro`) e a ação segue.
- Quando a ação roda numa transação, o marco é gravado na **mesma conexão**, sob `SAVEPOINT`, depois do ramo que muda o estado e nunca antes dele. Nunca abra uma segunda conexão dentro de uma transação aberta: ela espera a trava de escrita por 5 s e perde o marco. Conexão curta própria só onde a ação grava arquivo (publicação, desempenho) ou onde a rota chama depois de a ação fechar a transação dela.
- Caminho idempotente que retorna cedo (aprovação repetida, comando com a mesma `Idempotency-Key`, sessão já fechada, lote já resolvido) não grava marco.
- Marco sem canal não é gravado: `canal_id` nulo vira log `atividade_sem_canal` em nível `debug` e `registrar` devolve `False`.
- `ocorrido_em` é sempre gravado por `instante()` de `domain/atividade.py` (UTC, microssegundos sempre presentes, sufixo `+00:00`). As tabelas antigas misturam formatos (`isoformat()` sem `timespec`, sufixo `Z` no `publicacao.json`); todo valor lido delas passa por `datetime.fromisoformat(texto.replace("Z", "+00:00"))` antes.
- Parte de data dentro de uma chave usa o mesmo `instante()`.
- Texto vindo de fora (tema, título de vídeo, nome de canal de referência, regra de lição) é dado. No painel entra como filho de texto do React, nunca `dangerouslySetInnerHTML`. Na ferramenta da Mente a descrição leva `AVISO_DADOS`.
- Este plano cita funções pelo nome, não por número de linha. Leia o corpo real de cada função antes de mexer nela.
- Painel: componentes cliente começam com `"use client";`; leia `web/AGENTS.md` e o guia em `web/node_modules/next/dist/docs/` antes de criar a página. Painel só escuro. Nenhuma dependência nova. Tokens existentes de `:root` não mudam.
- Gráfico e filtros vêm de `web/components/graficos/` (base do Projeto 1). Os nomes de props valem como estão no código depois da onda final de correções do Projeto 1: leia `web/components/graficos/index.ts` e os arquivos que ele reexporta; não confie em nomes de memória (`Coluna.id`, não `chave`).
- Base medida em 2026-12-04 nesta worktree. Backend: `uv run pytest` tem 2 falhas que já existiam e não são deste plano (`tests/api/test_publication.py::test_get_publication_expoe_short_e_checklist`, bomba-relógio de data; `tests/services/test_subprocesso.py::test_cancellation_kills_descendant_after_root_exits_before_teardown`, só falha sob a suíte inteira). Painel: `npm run lint` tem 1 erro e 8 avisos antigos; `npx tsc --noEmit` tem 4 erros antigos. Nenhuma tarefa pode acrescentar falha, erro ou aviso.
- Commits em português no formato dos existentes (`feat: ...`, `feat(web): ...`), terminando com `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`. Nunca `git push`, nunca tocar a `main`.

## Decisões deste plano

Decisões tomadas por quem escreveu o plano, onde a spec deixou em aberto ou onde o código real difere da dica da spec. Cada uma com o motivo e o que custa se estiver errada.

1. **Paginação para o passado por par `(ocorrido_em, id)`, com `antes=<id>` na rota.** O servidor lê o `ocorrido_em` da linha `antes` e compara o par. Motivo: marco retroativo tem `id` alto e data antiga; paginar só por `id` embaralharia a ordem. Custo se errada: uma consulta.
2. **Marca de "o preenchimento já rodou": tabela de linha única `atividades_retroativas` na v17.** Motivo: não existe tabela de chave e valor; rodar a cada subida releria todo `publicacao.json`. Custo: uma tabela a mais.
3. **`video.concluido` também leva `finished_at` na chave**, como `video.falhou`. Motivo: execução concluída volta à fila ao editar ou refazer etapa e conclui de novo. Custo: nenhum (a spec só citou a falha).
4. **Lotes de Short e sessões da Mente varridos como órfãos na subida da API também viram `shorts.lote_falhou` e `mente.sessao_falhou`.** Motivo: são caminhos reais para "falhou" que a spec não listou. Custo: marcos a mais na subida depois de uma queda.
5. **`ator` de `video.concluido`, `video.falhou` e dos demais marcos de execução é quem pediu a execução** (`mente` se o snapshot tem a marca `mente_canal`, senão `criador`), com `conta_id` nulo quando ninguém agiu naquele instante. Motivo: a tela-modelo mostra "Mente" nesses marcos, e o filtro "Autor: Mente" tem de trazer o resultado dos vídeos dela. Custo: trocar por `sistema` é uma linha em `ator_da_execucao`.
6. **Uma ação que gera dois marcos grava os dois** (aprovar pauta: `pauta.aprovada` e `video.criado`; aprovar proposta de Short: `shorts.proposta_aprovada` e `video.criado`; aprovar promoção: `decisao.aprovada` e `fluxo.aprovado`). O painel esconde o marco de pauta ou de proposta quando a lista tem o `video.criado` da mesma execução (`fundirGemeos`). Motivo: o diário fica fiel e a Mente lê tudo; a tela-modelo só mostra "entrou na fila". Custo: uma função pura do painel.
7. **Ativar, pausar e retomar a Mente gravam marco a cada evento**, mesmo sem mudança de estado. Motivo: `mente_canal_eventos` já grava assim, e ao vivo e retroativo ficam iguais sem reconstruir estado. Custo: uma linha repetida se alguém clicar duas vezes.
8. **Marcos baseados em evento da Mente usam o `id` de `mente_canal_eventos` na chave.** `MenteRepository._evento` e `registrar_evento` passam a devolver o `id`. Motivo: mesma chave ao vivo e no retroativo, sem depender de data.
9. **`conta_id` desce das rotas por parâmetro opcional** (`conta_id: str | None = None`) em `enqueue_video`, `enfileirar`, `decidir_conflito_pauta`, `editar_run`, `request_retry_stage`, `Publicador.iniciar`, `publicar`, `ShortsRepository.descartar`, `aprovar_propostas` e `FluxosGeracaoRepository.criar`. Motivo: hoje a conta só existe na rota. Custo: assinaturas mais largas; chamadores antigos continuam válidos.
10. **O gráfico "Vídeos gerados por dia" lê `runs`** (dia local de `created_at`, estado final `completed` ou `failed`, sem importadas), como diz o rodapé da tela-modelo; a contagem por tipo do resumo lê `atividades`. Motivo: uma execução que falha duas vezes não pode contar duas falhas no gráfico. Custo: uma consulta.
11. **`video.criado` não entra para execução importada** (`is_read_only=1`): ela não foi gerada pelo Studio.
12. **Sugestão de canal feita pela Mente (`estado='sugerido'`) não vira marco**; só as quatro ações do criador sobre referências, como na spec.
13. **O preenchimento do passado não reconstrói `desempenho.registrado`, propostas de Short, nem a criação de fluxos do criador** (não há data confiável). `fluxo.criado` retroativo só para fluxos da Mente.
14. **Categoria aceita lista na rota** (`categoria=fluxo&categoria=estudo`), porque o filtro "Estudos e fluxos" da tela junta duas.
15. **`video.concluido` não leva duração neste projeto.** `runs.started_at` guarda o primeiro início e não é zerado quando a execução volta à fila; uma execução editada dias depois mostraria dias. O tempo de máquina correto sai dos eventos, no Projeto 3. Custo: a linha "concluído" fica sem "46 min" até lá.
16. **Agendamento cancelado no passado:** o `publicacao.json` perde `publicar_em` quando o agendamento é cancelado. O preenchimento trata essa publicação como `publicacao.agendada` e busca a data original no evento `agendamento_cancelado` da mesma execução; sem o evento, o título sai sem data ("agendado no YouTube"). Custo se errada: um título menos preciso.
17. **O agrupamento de vizinhos encadeia:** marcos a 0, 4 e 8 minutos ficam na mesma linha (cada um a até 5 minutos do anterior), mesmo com 8 minutos entre o primeiro e o último. Motivo: é o que a tela-modelo mostra ("entre 16:51 e 16:54") e evita partir uma rajada no meio. Custo: uma rajada longa vira uma linha só, com o intervalo à vista.
18. **Destino do clique decide pela categoria antes da execução:** decisão leva à aba Decisões, fluxo a Experimentos, estudo a Estudos, sessão da Mente ao Log; os demais marcos com execução levam à página da execução. Custo: trocar a ordem em `destinoDoMarco`.

## Review Focus

1. **Marco perdido por trava.** Um ponto de escrita que abre conexão própria dentro da transação da ação não falha no teste simples, só espera 5 s e perde o marco. Cada tarefa de ponto de escrita tem um teste que confere o marco gravado **dentro da mesma transação** (o marco existe e a ação não demorou), e a Tarefa 1 testa `registrar` com `conn` em transação.
2. **Erro no diário derrubando a ação.** Tabela `atividades` ausente ou insert inválido: a ação conclui, o log sai, e a transação da ação não fica envenenada (o `SAVEPOINT` é desfeito e liberado). Teste na Tarefa 1 e um por família nas Tarefas 3 a 7 (derruba a tabela, executa a ação, confere o efeito da ação).
3. **Marco duplicado.** A mesma chave gravada duas vezes (reenvio, retroativo depois do ao vivo) fica uma linha só. Teste na Tarefa 1 e na Tarefa 8 (preenchimento duas vezes, e preenchimento depois de escrita ao vivo com os mesmos dados).
4. **Formatos de data misturados.** `created_at` sem microssegundos, `Z` no `publicacao.json`, fuso do criador na virada do dia: o marco das 23:30 de Brasília cai no dia certo do resumo, e a ordem da lista é a do tempo. Testes nas Tarefas 2, 8 e 9.
5. **Canal alheio.** As rotas e a ferramenta só devolvem marcos do canal pedido; conta sem acesso recebe 404. Testes nas Tarefas 9 e 10.

---

## File Structure

| Arquivo | Responsabilidade |
|---|---|
| `src/forge/domain/atividade.py` | Tipos fechados, `Marco`, `instante`, `duracao_curta`, um construtor puro por tipo |
| `src/forge/services/atividades.py` | `registrar` (a única escrita) e `dados_da_execucao` (canal, tema e snapshot de uma execução) |
| `src/forge/repositories/atividades.py` | Leitura: lista paginada com filtros, contagem por dia, vídeos gerados por dia |
| `src/forge/services/atividades_retroativas.py` | Preenchimento do passado, uma vez, com marca |
| `src/forge/api/routes/atividades.py` | `GET /canais/{canal_id}/atividades` e `/atividades/resumo` |
| `src/forge/repositories/migrations.py`, `schema.py` | v17: `atividades`, índices, `atividades_retroativas` |
| pontos de escrita (Tarefas 3 a 7) | `services/control_plane.py`, `services/worker.py`, `repositories/board_criativo.py`, `repositories/shorts.py`, `services/shorts.py`, `services/publicacao.py`, `services/mente_canal_plano.py`, `repositories/mente_canal.py`, `repositories/mente_canal_plano.py`, `repositories/mente_canal_experimentos.py`, `repositories/fluxos_geracao.py`, `repositories/mente_canal_estudos.py`, rotas `runs.py`, `shorts.py`, `publication.py`, `mente_canal_estudos.py` |
| `src/forge/services/mente_canal_ferramentas.py` | Ferramenta `linha_do_tempo` |
| `web/lib/atividades.ts` | Tipos, `FontesAtividades`, funções puras (`fundirGemeos`, `agruparVizinhos`, `agruparPorDia`, textos) |
| `web/components/linha-do-tempo.tsx` | A tela (cliente) |
| `web/app/canais/[canal]/linha-do-tempo/page.tsx` | Página |
| `web/components/sidebar.tsx`, `sessao-studio.tsx`, `icons.tsx`, `app/globals.css` | Entrada na barra lateral, estilos `.linha-tempo-*`, tintas de categoria |
| `web/components/graficos/filtros-painel.tsx` | `OpcaoFiltro.cor` opcional (bolinha da categoria) |

---

### Task 1: Esquema v17, `Marco`, `registrar` e leitura

**Files:**
- Create: `src/forge/domain/atividade.py`, `src/forge/services/atividades.py`, `src/forge/repositories/atividades.py`
- Modify: `src/forge/repositories/migrations.py`, `src/forge/repositories/schema.py`
- Test: `tests/domain/test_atividade.py`, `tests/services/test_atividades.py`, `tests/repositories/test_atividades.py`; atualizar `tests/repositories/test_schema.py` e os `== 16` literais (`test_mente_canal_estudos.py`, `test_mente_canal_experimentos.py`, `test_mente_canal_plano.py`) para a constante `LATEST_SCHEMA_VERSION`

**Interfaces:**
- Produces:

```python
# domain/atividade.py
Categoria = Literal["producao", "publicacao", "mente", "decisao", "fluxo", "estudo"]
Ator = Literal["criador", "mente", "sistema"]
EstadoMarco = Literal["ok", "falha", "atencao"]
Origem = Literal["ao_vivo", "retroativo"]
TIPOS: dict[str, Categoria]          # os 34 tipos da spec, cada um com a sua categoria
def instante(quando: datetime) -> str            # UTC, isoformat(timespec="microseconds"); levanta ValueError se sem fuso
def ler_instante(texto: str) -> datetime         # aceita "Z", "+00:00", com ou sem microssegundos; devolve com fuso UTC

@dataclass(frozen=True)
class Marco:
    tipo: str
    identificador: str               # parte natural da chave
    canal_id: str | None
    titulo: str
    ocorrido_em: datetime            # com fuso
    ator: Ator | None = None
    conta_id: str | None = None
    run_id: str | None = None
    sessao_id: str | None = None
    fluxo_id: str | None = None
    versao: str | None = None
    detalhe: dict[str, Any] = field(default_factory=dict)
    estado: EstadoMarco | None = None
    origem: Origem = "ao_vivo"
    # __post_init__: tipo fora de TIPOS, titulo vazio ou ocorrido_em sem fuso levantam ValueError
    @property
    def chave(self) -> str            # f"{tipo}:{identificador}"
    @property
    def categoria(self) -> Categoria

# services/atividades.py
def registrar(alvo: sqlite3.Connection | Database, marco: Marco) -> bool
# True só quando inseriu linha nova. conn: SAVEPOINT / INSERT OR IGNORE / RELEASE na conn recebida;
# em sqlite3.Error: ROLLBACK TO + RELEASE, log e False. Database: conexão curta própria (autocommit).
def dados_da_execucao(conn: sqlite3.Connection, run_id: str) -> DadosExecucao | None
# DadosExecucao(canal_id: str | None, tema: str, snapshot: dict, somente_leitura: bool,
#               created_at: datetime, started_at: datetime | None, finished_at: datetime | None)

# repositories/atividades.py
class AtividadesRepository:
    def __init__(self, db) -> None
    def listar(self, canal: str, *, antes: int | None = None, depois: int | None = None, limite: int = 50,
               categorias: Sequence[str] = (), ator: str | None = None,
               de: datetime | None = None, ate: datetime | None = None) -> list[dict]
    def contagem_por_tipo(self, canal: str, de: datetime, ate: datetime) -> list[tuple[str, str]]   # (ocorrido_em, tipo)
    def execucoes_do_periodo(self, canal: str, de: datetime, ate: datetime) -> list[tuple[datetime, str]]  # (created_at, status) só completed/failed, is_read_only=0
```

Esquema (v17, estilo das migrações existentes; registrar `16: _upgrade_v16_to_v17`, constante vai a 17):

```sql
CREATE TABLE atividades (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  chave TEXT NOT NULL UNIQUE,
  canal_id TEXT NOT NULL,
  tipo TEXT NOT NULL,
  categoria TEXT NOT NULL CHECK(categoria IN ('producao','publicacao','mente','decisao','fluxo','estudo')),
  ator TEXT CHECK(ator IN ('criador','mente','sistema')),
  conta_id TEXT, run_id TEXT, sessao_id TEXT, fluxo_id TEXT, versao TEXT,
  titulo TEXT NOT NULL,
  detalhe_json TEXT NOT NULL DEFAULT '{}',
  estado TEXT CHECK(estado IN ('ok','falha','atencao')),
  ocorrido_em TEXT NOT NULL,
  origem TEXT NOT NULL CHECK(origem IN ('ao_vivo','retroativo'))
);
CREATE INDEX idx_atividades_canal_tempo ON atividades(canal_id, ocorrido_em DESC, id DESC);
CREATE INDEX idx_atividades_canal_categoria ON atividades(canal_id, categoria, ocorrido_em);
CREATE INDEX idx_atividades_run ON atividades(run_id);
CREATE TABLE atividades_retroativas (
  id INTEGER PRIMARY KEY CHECK(id = 1),
  concluido_em TEXT NOT NULL,
  marcos INTEGER NOT NULL
);
```

Regras de `listar`: ordem `ocorrido_em DESC, id DESC`. `antes=<id>`: lê o `ocorrido_em` dessa linha (do mesmo canal; `id` desconhecido devolve lista vazia) e filtra `(ocorrido_em, id) < (o, id)`. `depois=<id>`: `id > ?`, mesma ordem. `de` inclusivo, `ate` exclusivo, comparados como texto de `instante()`. Cada item é `dict(row)` com `detalhe` (JSON lido) no lugar de `detalhe_json`. `execucoes_do_periodo` seleciona uma faixa alargada em um dia para cada lado por texto e filtra pelo `datetime` lido com `ler_instante` (o `created_at` de `runs` não tem microssegundos fixos).

- [ ] **Step 1: Testes que falham**

```python
# tests/domain/test_atividade.py
def test_tipos_fechados_e_categorias():
    assert len(TIPOS) == 34
    assert TIPOS["video.criado"] == "producao" and TIPOS["shorts.lote_gerado"] == "producao"
    assert TIPOS["pauta.aprovada"] == "producao" and TIPOS["desempenho.registrado"] == "publicacao"
    assert TIPOS["mente.orcamento_esgotado"] == "mente" and TIPOS["decisao.dispensada"] == "decisao"
    assert TIPOS["fluxo.rebaixado"] == "fluxo" and TIPOS["licao.registrada"] == "estudo"

def test_marco_recusa_tipo_desconhecido_titulo_vazio_e_data_sem_fuso():
    quando = datetime(2026, 12, 4, 12, tzinfo=UTC)
    with pytest.raises(ValueError): Marco("video.inventado", "r1", "UC1", "x", quando)
    with pytest.raises(ValueError): Marco("video.criado", "r1", "UC1", " ", quando)
    with pytest.raises(ValueError): Marco("video.criado", "r1", "UC1", "x", datetime(2026, 12, 4, 12))

def test_chave_categoria_e_instante():
    m = Marco("video.criado", "r1", "UC1", "Vídeo longo entrou na fila", datetime(2026, 12, 4, 12, tzinfo=UTC))
    assert m.chave == "video.criado:r1" and m.categoria == "producao"
    assert instante(datetime(2026, 12, 4, 9, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))) == "2026-12-04T12:00:00.000000+00:00"
    assert ler_instante("2026-12-04T12:00:00Z") == ler_instante("2026-12-04T12:00:00.000000+00:00")
```

```python
# tests/services/test_atividades.py  (fixture `db` de tests/conftest.py)
def _marco(**k): return Marco("video.criado", k.pop("id", "r1"), k.pop("canal", "UC1"), "Vídeo longo entrou na fila",
                              datetime(2026, 12, 4, 12, tzinfo=UTC), **k)

def test_registrar_grava_e_nao_duplica(db):
    assert registrar(db, _marco(ator="mente", run_id="r1", detalhe={"texto": "Tema"})) is True
    assert registrar(db, _marco(ator="criador")) is False
    with db.connection() as conn:
        linhas = conn.execute("SELECT * FROM atividades").fetchall()
    assert len(linhas) == 1 and linhas[0]["ator"] == "mente" and linhas[0]["categoria"] == "producao"
    assert linhas[0]["ocorrido_em"] == "2026-12-04T12:00:00.000000+00:00"
    assert json.loads(linhas[0]["detalhe_json"]) == {"texto": "Tema"}

def test_registrar_na_transacao_da_acao_nao_abre_outra_conexao(db):
    inicio = time.monotonic()
    with db.transaction(immediate=True) as conn:
        assert registrar(conn, _marco()) is True
        assert conn.execute("SELECT COUNT(*) FROM atividades").fetchone()[0] == 1
    assert time.monotonic() - inicio < 1

def test_rollback_da_acao_leva_o_marco_junto(db):
    with pytest.raises(RuntimeError):
        with db.transaction(immediate=True) as conn:
            registrar(conn, _marco()); raise RuntimeError("acao falhou")
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM atividades").fetchone()[0] == 0

def test_erro_de_insercao_nao_derruba_nem_envenena_a_transacao(db):
    with db.transaction(immediate=True) as conn:
        conn.execute("DROP TABLE atividades")
        assert registrar(conn, _marco()) is False
        conn.execute("CREATE TABLE prova (x)")           # a transação segue utilizável
        conn.execute("INSERT INTO prova VALUES (1)")
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM prova").fetchone()[0] == 1
    # e o log `atividade_nao_registrada` saiu com a chave: envolva a chamada em `structlog.testing.capture_logs()`
    # (ou na captura de structlog que a suíte já usa) e confira o evento e o campo `chave`

def test_sem_canal_nao_grava(db):
    assert registrar(db, _marco(canal=None)) is False

def test_dados_da_execucao(db):
    # execução criada por ControlPlaneService.enfileirar com canal "UC1", tema "Tema" e snapshot {"formato": "short"}:
    #   canal_id "UC1", tema "Tema", snapshot == {"formato": "short"}, somente_leitura False, created_at com fuso
    # execução com canal_id nulo: canal_id None (e não levanta)
    # execução importada (is_read_only=1): somente_leitura True
    # created_at gravado sem microssegundos ("2026-12-04T03:00:00+00:00") e finished_at nulo: lidos sem erro
    # run_id desconhecido: None
```

```python
# tests/repositories/test_atividades.py
def test_listar_ordena_por_tempo_e_pagina_pelo_par(db):
    # retroativo inserido DEPOIS (id maior) com data mais antiga: a ordem é a do tempo, não a do id
    for ident, hora in (("a", 12), ("b", 13), ("c", 10)):
        registrar(db, Marco("mente.ativada", ident, "UC1", "Mente ativada", datetime(2026, 12, 4, hora, tzinfo=UTC)))
    repo = AtividadesRepository(db)
    assert [i["chave"][-1] for i in repo.listar("UC1")] == ["b", "a", "c"]
    primeira = repo.listar("UC1", limite=2)
    assert [i["chave"][-1] for i in repo.listar("UC1", antes=primeira[-1]["id"])] == ["c"]
    assert [i["chave"][-1] for i in repo.listar("UC1", depois=primeira[0]["id"])] == ["c"]   # id maior que o de "b"

def test_filtros_de_categoria_ator_periodo_e_canal(db): ...
    # dois canais, três categorias, dois atores, dois dias: cada filtro sozinho e combinados; outro canal nunca aparece;
    # `categorias=("fluxo","estudo")` traz as duas; `de` inclusivo e `ate` exclusivo

def test_antes_de_outro_canal_ou_inexistente_devolve_vazio(db): ...
def test_execucoes_do_periodo_ignora_importadas_e_estados_abertos(db): ...
    # runs com created_at "2026-12-04T03:00:00+00:00" (sem microssegundos), status completed/failed/queued, uma is_read_only=1
```

Em `test_schema.py`: `"atividades"` e `"atividades_retroativas"` entram em `TABLES`; os três índices entram em `APP_INDEXES` com as direções (`DESC` em `ocorrido_em` e `id` do primeiro). Teste de migração de versão antiga no padrão de `tests/repositories/test_mente_canal_plano.py` (derruba as duas tabelas, volta `schema_version` para 16, migra, confere `LATEST_SCHEMA_VERSION`).

- [ ] **Step 2:** `uv run pytest tests/domain/test_atividade.py tests/services/test_atividades.py tests/repositories/test_atividades.py tests/repositories/test_schema.py -q` falha por módulo ausente.
- [ ] **Step 3:** Implementar migração, domínio, serviço e repositório conforme as interfaces. O nome do `SAVEPOINT` é fixo (`atividade`); SQLite aceita aninhar o mesmo nome.
- [ ] **Step 4:** Os mesmos testes passam; `uv run pytest tests/repositories -q` passa.
- [ ] **Step 5: Commit** `feat: diario de atividades (esquema v17, marco e escrita)`

---

### Task 2: Construtores de marco (puros)

**Files:**
- Modify: `src/forge/domain/atividade.py`
- Test: `tests/domain/test_atividade_marcos.py`

**Interfaces:**
- Consumes: `Marco`, `instante` (Tarefa 1); `formato_da_run` de `domain/formato.py`.
- Produces: um construtor por linha da tabela abaixo. Todos aceitam `origem: Origem = "ao_vivo"` como último parâmetro nomeado e devolvem `Marco`. Mais:

```python
MARCA_MENTE_NO_SNAPSHOT = "mente_canal"          # teste confere que é igual a services.mente_canal_plano.MARCA_MENTE
def ator_da_execucao(snapshot: Mapping[str, Any]) -> Ator      # "mente" se a marca está no snapshot, senão "criador"
def sessao_da_execucao(snapshot) -> str | None                 # snapshot["mente_canal"]["sessao_id"], quando houver
def fluxo_da_execucao(snapshot) -> tuple[str | None, str | None, str | None]   # (id, versao, nome); sem fluxo no snapshot = ("padrao", None, "Padrão")
def nome_do_formato(snapshot) -> str                           # "Vídeo longo" | "Short"
def duracao_curta(segundos: float) -> str                      # "42 s", "46 min", "3 min 56 s" (abaixo de 10 min), "1 h 58 min"
ROTULO_ETAPA: dict[str, str]                                   # valor de StageName -> rótulo ("roteiro" -> "roteiro", "plano_midia" -> "plano de mídia", ...)
ROTULO_SESSAO = {"ciclo_diario": "Ciclo diário", "ciclo_semanal": "Ciclo semanal", "ciclo_manual": "Ciclo manual", "pedido_video": "Pedido de vídeo"}
```

`detalhe` de todo marco segue uma forma só, para o painel e a Mente não precisarem conhecer cada tipo: `{"texto": str | None, "notas": list[str], ...campos crus do tipo}`. `texto` é a frase de apoio (tema, título, regra); `notas` são pedaços curtos já prontos ("fluxo Comentários", "46 min"). Texto de fora é cortado a 200 caracteres com reticências.

| Construtor (parâmetros além de `origem`) | tipo | identificador | título | `texto` · `notas` · crus | estado | ator |
|---|---|---|---|---|---|---|
| `marco_video_criado(run_id, canal_id, tema, snapshot, quando, conta_id=None)` | `video.criado` | `run_id` | `"{Formato} entrou na fila"` | tema · `fluxo {nome}` · `formato`, `via` (`pauta` se `pauta_aprovada` no snapshot, `short_derivado` se `proposta_short`, senão `direto`) | — | `ator_da_execucao` |
| `marco_video_concluido(run_id, canal_id, tema, snapshot, concluido_em)` | `video.concluido` | `run_id:instante(concluido_em)` | `"{Formato} concluído"` | tema · `fluxo {nome}` (sem duração: decisão 15) · `formato` | `ok` | `ator_da_execucao` |
| `marco_video_falhou(run_id, canal_id, tema, snapshot, etapa, codigo, mensagem, falhou_em)` | `video.falhou` | `run_id:instante(falhou_em)` | `"{Formato} falhou em {rótulo da etapa}"` (sem etapa: `"{Formato} falhou"`) | tema · `fluxo {nome}`, mensagem (até 120) · `etapa`, `codigo` | `falha` | `ator_da_execucao` |
| `marco_video_cancelado(run_id, canal_id, tema, snapshot, quando, conta_id=None)` | `video.cancelado` | `run_id` | `"{Formato} cancelado por conflito de pauta"` | tema | `atencao` | `criador` |
| `marco_video_editado(comando_id, run_id, canal_id, tema, snapshot, mudou, quando, conta_id=None)` | `video.editado` | `comando_id` | `"{Formato} editado"` | tema · uma nota por chave de `mudou` (`legenda`, `cauda final`, `N imagens`) · `mudou` | — | `criador` |
| `marco_etapa_refeita(comando_id, run_id, canal_id, tema, snapshot, etapa, quando, conta_id=None)` | `etapa.refeita` | `comando_id` | `"Etapa {rótulo} refeita"` | tema · `etapa` | — | `criador` |
| `marco_publicacao_concluida(run_id, canal_id, video_id, titulo_video, snapshot, publicar_em, quando, fuso, ator=None, conta_id=None, foi_agendada=False)` | `publicacao.agendada` se `publicar_em` ou `foi_agendada`, senão `publicacao.enviada` | `run_id:video_id` | `"{Formato} agendado para {dd/mm} às {hh:mm}"` (no `fuso`); agendada sem `publicar_em`: `"{Formato} agendado no YouTube"`; enviada: `"{Formato} enviado ao YouTube, privado"` | título do vídeo · `video_id`, `publicar_em` | `ok` | o recebido |
| `marco_publicacao_falhou(run_id, canal_id, titulo_video, snapshot, codigo, erro, quando, ator=None, conta_id=None)` | `publicacao.falhou` | `run_id:instante(quando)` | `"Envio ao YouTube falhou"` | título · erro (até 120) · `codigo` | `falha` | o recebido |
| `marco_agendamento_cancelado(evento_id, run_id, canal_id, video_id, titulo_video, publicar_em, quando, conta_id)` | `publicacao.agendamento_cancelado` | `evento_id` | `"Agendamento cancelado"` | título (ou `None`) · `video_id`, `publicar_em` | `atencao` | `criador` |
| `marco_desempenho_registrado(run_id, canal_id, video_id, titulo_video, janela, visualizacoes, quando, conta_id)` | `desempenho.registrado` | `run_id:janela:instante(quando)` | `"Desempenho de {janela} dias registrado"` | título · `{n} views` em pt-BR · `janela`, `visualizacoes` | — | `criador` |
| `marco_lote_shorts(lote_id, run_id, canal_id, tema, propostas, erro, quando)` | `shorts.lote_gerado` se `erro is None`, senão `shorts.lote_falhou` | `lote_id` | `"{n} propostas de Short geradas"` (1: `"1 proposta de Short gerada"`) ou `"Geração de propostas de Short falhou"` | tema do longo · erro (até 120) · `propostas` | `ok` / `falha` | `None` |
| `marco_proposta_short(proposta_id, aprovada, run_id, canal_id, gancho, quando, ator, conta_id=None)` | `shorts.proposta_aprovada` / `shorts.proposta_descartada` | `proposta_id` | `"Proposta de Short aprovada"` / `"Proposta de Short descartada"` | gancho | — | o recebido |
| `marco_pauta_aprovada(aprovacao_id, run_id, canal_id, titulo_pauta, fluxo_id, quando, ator, conta_id=None, sessao_id=None)` | `pauta.aprovada` | `aprovacao_id` | `"Pauta aprovada"` | título da pauta | — | o recebido |
| `marco_mente_estado(evento_id, acao, canal_id, conta_id, quando)` (`acao` em `ativar`, `pausar`, `retomar`; outra levanta) | `mente.ativada` / `mente.pausada` / `mente.retomada` | `evento_id` | `"Mente ativada"` / `"Mente pausada"` / `"Mente retomada"` | — | — | `criador` |
| `marco_sessao_mente(sessao_id, canal_id, tipo, estado, conta_id, ferramentas, custo_usd, iniciada_em, terminada_em, erro_codigo, erro)` | por `estado`: `concluida` → `mente.sessao_concluida`; `falhou` → `mente.sessao_falhou`; `orcamento_esgotado` → `mente.orcamento_esgotado`. `tipo == "conversa"` ou outro estado: devolve `None` | `sessao_id` | `"{Rótulo da sessão} concluído"` / `"... falhou"` / `"... parou: orçamento esgotado"` | erro (até 120) · `{n} ferramentas usadas`, `US$ {custo}` com vírgula e 2 casas (omitida se nulo), duração · `tipo`, `erro_codigo` | `ok` / `falha` / `atencao` | `mente` |
| `marco_decisao_criada(decisao_id, canal_id, tipo_decisao, titulo_decisao, quando, run_id=None, fluxo_id=None, versao=None, sessao_id=None)` | `decisao.criada` | `decisao_id` | por tipo: `video` → `"Vídeo aguarda aprovação para publicar"`; `promocao` → `"Promoção de fluxo proposta"`; `run_reprovada` → `"Aviso de vídeo reprovado"` | título da decisão · `tipo_decisao` | `atencao` | `mente` se `promocao`, senão `sistema` |
| `marco_decisao_resolvida(decisao_id, canal_id, tipo_decisao, resultado, titulo_decisao, motivo, conta_id, quando, run_id=None, fluxo_id=None, versao=None)` (`resultado` em `aprovada`, `recusada`, `dispensada`) | `decisao.aprovada` / `.recusada` / `.dispensada` | `decisao_id` | `video`: `"Vídeo aprovado para publicação"` / `"Vídeo recusado para publicação"`; `promocao`: `"Promoção de fluxo aprovada"` / `"... recusada"`; `dispensada`: `"Aviso de vídeo reprovado dispensado"` | título · motivo (até 120) · `tipo_decisao` | — | `criador` |
| `marco_fluxo_criado(canal_id, fluxo_id, versao, nome, quando, ator, conta_id=None, sessao_id=None)` | `fluxo.criado` | `canal_id:fluxo_id` | `"Fluxo criado"` | nome | — | o recebido |
| `marco_fluxo_decidido(evento_id, canal_id, fluxo_id, versao, nome, aprovado, motivo, conta_id, quando)` | `fluxo.aprovado` / `fluxo.rebaixado` | `evento_id` | `"Fluxo aprovado"` / `"Fluxo rebaixado"` | nome (ou o `fluxo_id`) · motivo (até 120) | `ok` / `atencao` | `criador` |
| `marco_referencia(evento_id, acao, canal_id, ref_canal_id, titulo_ref, conta_id, quando)` (`acao` em `adicionada`, `aceita`, `descartada`, `removida`) | `referencia.{acao}` | `evento_id` | `"Canal de referência adicionado"` / `"... aceito"` / `"... descartado"` / `"... removido"` | título (ou o id) · `ref_canal_id` | — | `criador` |
| `marco_licao(licao_id, canal_id, sessao_id, regra, confianca, amostra, quando)` | `licao.registrada` | `licao_id` | `"Lição registrada"` | regra · `confiança {x}`, `{n} vídeos` · `confianca`, `amostra` | — | `mente` |

`run_id`, `sessao_id`, `fluxo_id`, `versao` e `conta_id` do `Marco` são preenchidos sempre que o construtor os recebe ou os tira do snapshot (`sessao_da_execucao`, `fluxo_da_execucao`).

- [ ] **Step 1: Testes que falham** — `tests/domain/test_atividade_marcos.py`, um teste por construtor conferindo `tipo`, `chave`, `titulo`, `estado`, `ator`, `detalhe["texto"]`, `detalhe["notas"]` e as ligações. Casos obrigatórios, com estes valores:

```python
SNAP_MENTE = {"mente_canal": {"sessao_id": "s1"}, "fluxo_geracao": {"id": "comentarios", "nome": "Comentários"}}
Q = datetime(2026, 12, 4, 14, 0, tzinfo=UTC)

def test_video_criado_pela_mente_num_short():
    m = marco_video_criado("r1", "UC1", "Tema X", {**SNAP_MENTE, "formato": "short", "proposta_short": {}}, Q)
    assert (m.chave, m.titulo, m.ator, m.sessao_id, m.fluxo_id) == ("video.criado:r1", "Short entrou na fila", "mente", "s1", "comentarios")
    assert m.detalhe["texto"] == "Tema X" and m.detalhe["notas"] == ["fluxo Comentários"] and m.detalhe["via"] == "short_derivado"

def test_video_concluido_leva_o_instante_na_chave():
    m = marco_video_concluido("r1", "UC1", "Tema", {}, Q)
    assert m.chave == "video.concluido:r1:2026-12-04T14:00:00.000000+00:00"
    assert m.titulo == "Vídeo longo concluído" and m.estado == "ok" and m.ator == "criador"
    assert m.detalhe["notas"] == ["fluxo Padrão"]

def test_video_falhou_no_roteiro():
    m = marco_video_falhou("r1", "UC1", "Tema", SNAP_MENTE, "roteiro", "quality_gate_failed", "reprovado no gate", Q)
    assert m.titulo == "Vídeo longo falhou em roteiro" and m.estado == "falha" and m.detalhe["etapa"] == "roteiro"

def test_publicacao_agendada_usa_o_fuso_do_criador():
    m = marco_publicacao_concluida("r1", "UC1", "vid", "Título", {"formato": "short"}, "2026-12-03T23:00:00Z", Q,
                                   ZoneInfo("America/Sao_Paulo"), ator="criador", conta_id="c1")
    assert m.tipo == "publicacao.agendada" and m.titulo == "Short agendado para 03/12 às 20:00" and m.chave == "publicacao.agendada:r1:vid"

def test_publicacao_enviada_sem_data():        # tipo publicacao.enviada, "Vídeo longo enviado ao YouTube, privado"
def test_publicacao_agendada_sem_a_data_original():   # foi_agendada=True, publicar_em=None: tipo publicacao.agendada, "Vídeo longo agendado no YouTube"
def test_sessao_conversa_nao_vira_marco():     # devolve None; idem estado "pausada"
def test_sessao_orcamento_esgotado():          # "Ciclo diário parou: orçamento esgotado", estado atencao, notas ["21 ferramentas usadas", "US$ 0,94", "3 min 37 s"]
def test_lote_de_shorts_singular_plural_e_falha():
def test_decisao_criada_e_resolvida_por_tipo():   # os seis títulos da tabela
def test_texto_de_fora_e_cortado_em_200():
def test_duracao_curta():                      # 42 -> "42 s"; 236 -> "3 min 56 s"; 2760 -> "46 min"; 7080 -> "1 h 58 min"
def test_marca_da_mente_e_a_mesma_do_servico():   # MARCA_MENTE_NO_SNAPSHOT == mente_canal_plano.MARCA_MENTE
def test_acao_desconhecida_levanta():          # marco_mente_estado(..., "apagar", ...) e marco_referencia(..., "x", ...)
```

- [ ] **Step 2:** `uv run pytest tests/domain/test_atividade_marcos.py -q` falha.
- [ ] **Step 3:** Implementar os construtores conforme a tabela. `domain/` não importa de `services/`.
- [ ] **Step 4:** Passa; `uv run pytest tests/domain -q` passa.
- [ ] **Step 5: Commit** `feat: construtores dos marcos do diario`

---

### Task 3: Marcos de produção (fila, worker, edição)

**Files:**
- Modify: `src/forge/services/control_plane.py`, `src/forge/services/worker.py`, `src/forge/api/routes/runs.py`
- Test: `tests/services/test_atividades_producao.py`

**Interfaces:**
- Consumes: `registrar`, `dados_da_execucao` (Tarefa 1); construtores `marco_video_*`, `marco_etapa_refeita` (Tarefa 2).
- Produces: parâmetro `conta_id: str | None = None` em `ControlPlaneService.enqueue_video`, `enfileirar`, `decidir_conflito_pauta`, `editar_run` e `request_retry_stage`; as rotas de `api/routes/runs.py` passam `conta_atual(request)`.

Pontos de escrita, todos na `conn` da transação da ação:

| Função | Onde | Marco |
|---|---|---|
| `ControlPlaneService.enfileirar` | depois do evento `run.queued`, antes do `return` | `marco_video_criado` com `run.created_at` |
| `Worker._fechar_run`, ramo de falha | depois do `save_run` com `FAILED` | `marco_video_falhou` (etapa, código e mensagem da etapa que falhou; `now` é o `finished_at` gravado) |
| `Worker._fechar_run`, ramo da validação | depois do evento `run.completed` | `marco_video_concluido` (`now` é o `finished_at` gravado) |
| `ControlPlaneService.decidir_conflito_pauta`, ação `cancelar` | depois do evento `run.cancelled` | `marco_video_cancelado` |
| `ControlPlaneService.editar_run` | depois de `_reiniciar_a_partir_de`, só quando o comando foi criado agora | `marco_video_editado` (`mudou` do próprio método) |
| `ControlPlaneService.request_retry_stage` | idem | `marco_etapa_refeita` |

Canal, tema e snapshot vêm de `dados_da_execucao(conn, run_id)` onde a função não os tem. Nunca registre dentro de `_reiniciar_a_partir_de` (é compartilhado por editar e refazer). A saída antecipada de `_fechar_run` por lease perdido não grava nada.

- [ ] **Step 1: Testes que falham.** Use os padrões de fixture que já existem para o control plane e o worker (`tests/services/test_control_plane*.py`, `tests/services/test_worker*.py`; reaproveite os helpers deles para montar uma execução que conclui e uma que falha). Testes:

```python
def test_enfileirar_grava_video_criado_na_mesma_transacao(db):
    with db.transaction(immediate=True) as conn:
        _, run = ControlPlaneService.enfileirar(conn, tema="Tema", tese=None, priority=50, config_snapshot={},
                                                workflow_version=1, git_commit="x", canal_id="UC1", conta_id="c1")
        linha = conn.execute("SELECT * FROM atividades WHERE chave=?", (f"video.criado:{run.id}",)).fetchone()
        assert linha["ator"] == "criador" and linha["conta_id"] == "c1" and linha["run_id"] == run.id

def test_enfileirar_sem_canal_nao_grava(db): ...
def test_execucao_da_mente_sai_com_ator_mente(db): ...          # snapshot com a marca
def test_worker_grava_concluido_com_finished_at_na_chave(...): ...
def test_worker_grava_falha_com_etapa_e_codigo(...): ...
def test_falha_refeita_e_falha_de_novo_gera_dois_marcos(...): ...   # chaves diferentes pelo instante
def test_cancelar_por_conflito_de_pauta_grava_cancelado(...): ...
def test_editar_grava_uma_vez_mesmo_com_a_chave_de_idempotencia_repetida(...): ...
def test_refazer_etapa_grava_etapa_refeita(...): ...
def test_tabela_ausente_nao_derruba_o_enfileiramento(db): ...      # DROP TABLE atividades; enfileirar cria a execução
def test_rota_de_criar_video_passa_a_conta(client, services): ... # POST /api/videos; marco com conta_id "pessoa"
```

- [ ] **Step 2:** `uv run pytest tests/services/test_atividades_producao.py -q` falha.
- [ ] **Step 3:** Implementar os seis pontos e os parâmetros `conta_id`.
- [ ] **Step 4:** Passa; `uv run pytest tests/services/test_control_plane.py tests/services/test_worker.py tests/services/test_worker_acceptance.py tests/api/test_runs.py -q` (os que existirem com esses nomes; descubra os arquivos reais com `ls tests/services tests/api`) continua passando.
- [ ] **Step 5: Commit** `feat: marcos de producao no diario`

---

### Task 4: Marcos de pauta e de Shorts

**Files:**
- Modify: `src/forge/repositories/board_criativo.py`, `src/forge/repositories/shorts.py`, `src/forge/services/shorts.py`, `src/forge/api/routes/shorts.py`, `src/forge/services/mente_canal_plano.py` (só o repasse do ator em `aprovar_short`)
- Test: `tests/services/test_atividades_pauta_shorts.py`

**Interfaces:**
- Consumes: `registrar`, `dados_da_execucao`, `marco_pauta_aprovada`, `marco_lote_shorts`, `marco_proposta_short`.
- Produces: `ShortsRepository.descartar(proposta_ids, *, conta_id=None)`; `aprovar_propostas(..., conta_id=None)` em `services/shorts.py`; a rota de descarte e a de aprovação passam `conta_atual(request)`.

| Função | Onde | Marco |
|---|---|---|
| `BoardRepository.aprovar` | depois do `INSERT INTO aprovacoes_pauta`, fora do ramo `existente` | `marco_pauta_aprovada(ator="criador", conta_id=<conta do board>)` |
| `aprovar_pela_mente` | depois do `INSERT` | `marco_pauta_aprovada(ator="mente", sessao_id=...)` |
| `ShortsRepository.concluir_lote` | depois dos `INSERT` das propostas, só quando o `UPDATE` mudou a linha | `marco_lote_shorts(erro=None, propostas=len(propostas))` |
| `ShortsRepository.falhar_lote` | depois do `UPDATE`, só quando mudou linha (passe a conferir `rowcount`) | `marco_lote_shorts(erro=erro)` |
| `liberar_lotes_orfaos` | leia `id` e `run_id` dos lotes `gerando` na mesma transação antes do `UPDATE`; um marco por lote | `marco_lote_shorts(erro="interrompido")` |
| `ShortsRepository.aprovar` | depois do `UPDATE ... status='aprovada'`, não no `continue` de proposta já aprovada | `marco_proposta_short(aprovada=True)`; `ator` é `mente` quando o snapshot extra tem a marca, senão `criador` |
| `ShortsRepository.descartar` | por proposta cujo `UPDATE` mudou linha | `marco_proposta_short(aprovada=False, ator="criador")` |

O canal e o tema do lote e da proposta vêm da execução longa (`dados_da_execucao(conn, run_id_longo)`); canal nulo simplesmente não grava. O `gancho` vem do JSON da proposta.

- [ ] **Step 1: Testes que falham** — um por linha da tabela (marco presente, chave esperada, ator), mais: aprovação de pauta repetida não duplica; `falhar_lote` em lote já `pronto` não grava; descartar proposta já aprovada não grava; `liberar_lotes_orfaos` com dois lotes presos grava dois marcos `shorts.lote_falhou`; aprovar pauta grava também `video.criado` da mesma execução (Tarefa 3) na mesma transação; tabela ausente não impede aprovar a pauta.
- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Passa; `uv run pytest tests -q -k "board or shorts"` continua passando.
- [ ] **Step 5: Commit** `feat: marcos de pauta e de shorts no diario`

---

### Task 5: Marcos de publicação e de desempenho

**Files:**
- Modify: `src/forge/services/publicacao.py`, `src/forge/api/routes/publication.py`, `src/forge/services/mente_canal_plano.py`, `src/forge/cli.py` (só se a assinatura de `publicar` exigir), `src/forge/repositories/mente_canal.py` (`registrar_evento` e `_evento` devolvem o `id` do evento)
- Test: `tests/services/test_atividades_publicacao.py`

**Interfaces:**
- Consumes: `registrar`, `dados_da_execucao`, `marco_publicacao_concluida`, `marco_publicacao_falhou`, `marco_agendamento_cancelado`, `marco_desempenho_registrado`.
- Produces: `MenteRepository._evento(...) -> int` e `registrar_evento(...) -> int` (o `lastrowid`); `publicar(..., ator: Ator | None = None, conta_id: str | None = None)` e `Publicador.iniciar(..., ator=None, conta_id=None)`.

A publicação grava arquivo, não banco. Aqui `registrar` recebe um `Database` (conexão curta própria), aberto como `_publicar` já faz para `invalidar_catalogo` (`settings.studio_db_path`, só se o arquivo existe). Canal: `estado.canal_id`, e na falta dele `runs.canal_id`. Tema, formato e snapshot: `dados_da_execucao` numa conexão curta; execução desconhecida do banco não grava marco. Fuso do título: `ZoneInfo(settings.mente_canal_fuso)`.

| Função | Onde | Marco |
|---|---|---|
| `_publicar`, caminho feliz | depois de `etapa = "concluida"` e `salvar()` | `marco_publicacao_concluida(publicar_em=estado.publicar_em, quando=<atualizado_em gravado>)` |
| `_publicar`, `except YouTubeError` | depois do `salvar()` da falha, antes do `raise` | `marco_publicacao_falhou(codigo=erro.codigo, quando=<atualizado_em gravado>)` |
| `registrar_falha_inesperada` | depois de gravar a falha | `marco_publicacao_falhou(codigo="unexpected", quando=<atualizado_em gravado>)` |
| `PlanoMente.cancelar_agendamento` | depois de `marcar_agendamento_cancelado` e de `registrar_evento` | `marco_agendamento_cancelado(evento_id=<id devolvido>, conta_id=conta)`, com `registrar(self.db, ...)` |
| rota `PUT /runs/{run_id}/desempenho` | depois de `salvar_medicao` | `marco_desempenho_registrado(conta_id=conta_atual(request))` |

Quem passa `ator` e `conta_id`: a rota `POST /runs/{run_id}/publication` (`ator="criador"`, `conta_atual`); `executores_reais.publicar` da Mente (`ator="mente"`, conta do dono); a CLI não passa (marco com ator nulo). Recusa antes de existir `publicacao.json` não grava marco. Retomada de um envio conclui uma vez só.

- [ ] **Step 1: Testes que falham.** Use o cliente falso do YouTube que `tests/services/test_publicacao*.py` já usa.

```python
def test_envio_privado_grava_publicacao_enviada(...):      # chave "publicacao.enviada:<run>:<video_id>", ator e conta recebidos
def test_envio_agendado_grava_publicacao_agendada(...):    # título com dd/mm e hh:mm no fuso configurado
def test_falha_do_youtube_grava_publicacao_falhou_e_relevanta(...):
def test_falha_inesperada_grava_publicacao_falhou(...):
def test_recusa_antes_do_estado_nao_grava(...):            # JaPublicado / PublicacaoRecusada
def test_sem_banco_do_studio_a_publicacao_segue(...):      # studio_db_path inexistente: publica e não grava
def test_cancelar_agendamento_grava_marco_com_o_id_do_evento(...):
def test_registrar_desempenho_grava_marco(client, services, ...):
def test_registrar_evento_devolve_o_id(...):
```

- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Passa; `uv run pytest tests -q -k "publicacao or publication or desempenho"` mantém o resultado de antes (a falha antiga `test_get_publication_expoe_short_e_checklist` é a única tolerada).
- [ ] **Step 5: Commit** `feat: marcos de publicacao e desempenho no diario`

---

### Task 6: Marcos da Mente e das decisões

**Files:**
- Modify: `src/forge/repositories/mente_canal.py`, `src/forge/repositories/mente_canal_plano.py`
- Test: `tests/services/test_atividades_mente.py`

**Interfaces:**
- Consumes: `registrar`, `marco_mente_estado`, `marco_sessao_mente`, `marco_decisao_criada`, `marco_decisao_resolvida`; `_evento` devolvendo `int` (Tarefa 5).

| Função | Onde | Marco |
|---|---|---|
| `MenteRepository.ativar` | depois de `self._evento(...)` | `marco_mente_estado(evento_id, "ativar", ...)` |
| `MenteRepository._definir_pausa` | depois de `self._evento(...)` | `marco_mente_estado(evento_id, "pausar" ou "retomar", ...)` |
| `MenteRepository.fechar_sessao` | depois do `UPDATE`, antes do `return True`. Amplie o `SELECT` inicial para ler também `tipo`, `canal_id`, `conta_id`, `iniciada_em`, `ferramentas` | `marco_sessao_mente(...)`; `None` (conversa, estado `pausada`) não grava. Use o total de ferramentas e o custo já somados |
| `liberar_sessoes_orfas` | leia as sessões `em_andamento` na mesma transação antes do `UPDATE`; um marco por sessão | `marco_sessao_mente(estado="falhou", erro_codigo="interrompida")` |
| `PlanoRepository.criar_decisao` | dentro do `if cursor.rowcount:` | `marco_decisao_criada` |
| `PlanoRepository.resolver` | ao lado do `_evento` da resolução | `marco_decisao_resolvida(resultado=<estado novo>, conta_id=conta)` |

- [ ] **Step 1: Testes que falham** — ativar, pausar e retomar gravam um marco cada com a chave `mente.<x>:<id do evento>`; fechar um ciclo diário como `concluida`, `falhou` e `orcamento_esgotado` grava o tipo certo com as notas; fechar uma `conversa` não grava; fechar duas vezes grava um só; `liberar_sessoes_orfas` com um ciclo e uma conversa presos grava só o do ciclo; `criar_decisao` repetida grava um marco; resolver decisão `video` aprovada, `promocao` recusada e `run_reprovada` dispensada gravam os títulos da tabela da Tarefa 2; tabela ausente não impede fechar a sessão nem resolver a decisão.
- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Passa; `uv run pytest tests -q -k "mente_canal"` continua passando.
- [ ] **Step 5: Commit** `feat: marcos da mente e das decisoes no diario`

---

### Task 7: Marcos de fluxo e de estudo

**Files:**
- Modify: `src/forge/repositories/fluxos_geracao.py`, `src/forge/repositories/mente_canal_experimentos.py`, `src/forge/repositories/mente_canal_estudos.py`, `src/forge/api/routes/runs.py` (rota de criar fluxo), `src/forge/api/routes/mente_canal_estudos.py`
- Test: `tests/services/test_atividades_fluxo_estudo.py`

**Interfaces:**
- Consumes: `registrar`, `marco_fluxo_criado`, `marco_fluxo_decidido`, `marco_referencia`, `marco_licao`; `registrar_evento` devolvendo `int` (Tarefa 5).
- Produces: `FluxosGeracaoRepository.criar(entrada, *, canal_id=None, conta_id=None)`.

| Função | Onde | Marco |
|---|---|---|
| `FluxosGeracaoRepository.criar` | depois do `INSERT`, na mesma transação | `marco_fluxo_criado(ator="criador", conta_id=..., quando=agora)` |
| `ExperimentosRepository.criar_fluxo_mente` | depois do `INSERT` em `mente_canal_fluxo_versoes` | `marco_fluxo_criado(ator="mente", sessao_id=..., quando=<criada_em>)` |
| `ExperimentosRepository.decidir` | ao lado do `_evento` | `marco_fluxo_decidido(evento_id, aprovado=(acao == "aprovar"), nome=<nome lido de fluxos_geracao na mesma conn, ou None>)` |
| rotas de referências (`adicionar_referencia`, `_mudar`, `remover_referencia`) | depois de `registrar_evento`, com `registrar(db, ...)` (a ação já fechou a transação dela) | `marco_referencia(evento_id, acao, titulo_ref=...)`; na remoção, leia o título antes de remover |
| `EstudosRepository.gravar_licao` | depois do `INSERT`, na mesma transação, com o `lastrowid` | `marco_licao` |

- [ ] **Step 1: Testes que falham** — criar fluxo pelo criador (rota) grava `fluxo.criado:<canal>:<fluxo_id>` com a conta; criar pela Mente grava com `ator="mente"` e a sessão; aprovar, rebaixar e aprovar de novo o mesmo fluxo gravam três marcos (chaves pelos ids dos eventos); as quatro ações de referência pela rota gravam o tipo e o título certos; registrar lição grava `licao.registrada:<id>`; sugestão de canal feita pela Mente (`estado='sugerido'`) não grava; tabela ausente não impede decidir o fluxo.
- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Passa; `uv run pytest tests -q -k "fluxo or estudos or experimentos"` continua passando.
- [ ] **Step 5: Commit** `feat: marcos de fluxo e de estudo no diario`

---

### Task 8: Preenchimento do passado

**Files:**
- Create: `src/forge/services/atividades_retroativas.py`
- Modify: `src/forge/api/app.py`
- Test: `tests/services/test_atividades_retroativas.py`

**Interfaces:**
- Consumes: todos os construtores (Tarefa 2), `registrar` (Tarefa 1), `ler_estado` de `services/publicacao.py`.
- Produces:

```python
def marcos_do_passado(db, runs_dir: Path, fuso: ZoneInfo) -> list[Marco]   # só lê (banco e publicacao.json); todos com origem="retroativo"
def preencher(db, runs_dir: Path, fuso: ZoneInfo) -> int                   # grava os marcos numa transação; devolve quantos entraram
def preencher_uma_vez(db, runs_dir: Path, fuso: ZoneInfo) -> int | None    # None se a marca existe; senão preenche e grava a marca
```

Fontes e o que cada uma gera (mesmos construtores e mesmas chaves da escrita ao vivo):

| Fonte | Marcos |
|---|---|
| `runs` JOIN `videos`, `is_read_only = 0`, `canal_id` não nulo | `video.criado` (`created_at`); `video.concluido` se `status='completed'` e `video.falhou` se `status='failed'` (`finished_at`; etapa e mensagem de `failure_code`/`failure_message`, etapa nula); `video.cancelado` se `status='cancelled'` |
| `commands` (`type='editar'` e `type='retry_stage'`, com `applied_at` ou `created_at`) | `video.editado` (`mudou` vazio), `etapa.refeita` (`stage`) |
| `shorts_lotes` (`status` em `pronto`, `falhou`) | `shorts.lote_gerado` (número de propostas do lote) / `shorts.lote_falhou` (`concluido_em`, ou `criado_em`) |
| `aprovacoes_pauta` | `pauta.aprovada` (`origem` dá o ator; `mente_sessao_id`) |
| `mente_canal_sessoes` fechadas, `tipo != 'conversa'` | `mente.sessao_concluida` / `.sessao_falhou` / `.orcamento_esgotado` (`terminada_em`) |
| `mente_canal_eventos` | `ativar`/`pausar`/`retomar` → `mente.*`; `referencia_*` → `referencia.*` (título de `mente_canal_referencias` quando ainda existe); `fluxo_aprovado`/`fluxo_rebaixado` → `fluxo.*` (`detalhe` JSON com `fluxo_id`, `versao`, `motivo`); `agendamento_cancelado` → `publicacao.agendamento_cancelado` |
| `mente_canal_decisoes` | `decisao.criada` (`criada_em`) e, se resolvida, `decisao.aprovada`/`.recusada`/`.dispensada` (`decidido_em`, `decidido_por`) |
| `mente_canal_fluxo_versoes`, `origem='mente'` | `fluxo.criado` (`criada_em`, `sessao_id`) |
| `mente_canal_licoes` | `licao.registrada` |
| `<runs_dir>/<run_id>/video/publicacao.json` com `etapa` `concluida` ou `falhou` | um marco só, do último estado: `publicacao.agendada` se há `publicar_em` **ou** `agendamento_cancelado_em` (neste caso `foi_agendada=True`, e `publicar_em` vem do `detalhe` do evento `agendamento_cancelado` da mesma execução, quando existe), senão `publicacao.enviada`; `publicacao.falhou` para `falhou`. `quando` = `atualizado_em`; `ator` nulo, salvo execução presente em `mente_canal_publicacoes` (`ator="mente"`) |

Regras:

- Execução com `canal_id` nulo fica de fora; a contagem sai no log `atividades_retroativas_sem_canal` (`execucoes=N`).
- `decisao.resolvida` em estado `pendente` não existe; os eventos `decisao_*` de `mente_canal_eventos` não são relidos (a tabela de decisões já os cobre).
- Linha ilegível (JSON inválido, data que não lê, `publicacao.json` corrompido) é pulada com log `atividade_retroativa_ignorada` (`fonte`, `id`, `erro`) e não interrompe o resto.
- `marcos_do_passado` lê os arquivos **antes** de `preencher` abrir a transação de escrita (o worker divide a trava). `preencher` grava tudo numa transação `immediate`, com `registrar(conn, marco)`.
- `preencher_uma_vez` grava a linha de `atividades_retroativas` (`concluido_em`, `marcos`) na mesma transação do preenchimento, só quando ele terminou sem exceção.
- Em `create_app`, depois das varreduras `liberar_*_orfas`: `preencher_uma_vez(db, settings.studio_runs_dir, ZoneInfo(settings.mente_canal_fuso))` dentro de `try/except Exception` com log `atividades_retroativas_falhou`. A subida da API nunca falha por causa dele.

- [ ] **Step 1: Testes que falham**

```python
def test_preencher_gera_os_marcos_de_cada_fonte(db, tmp_path): ...
    # monta: execução concluída, falha, cancelada, uma importada, uma sem canal; comando editar e retry; lote pronto e falho;
    # aprovação do criador e da Mente; sessão ciclo concluída e conversa; eventos ativar/pausar/referencia_adicionada/fluxo_aprovado;
    # decisão pendente e decisão aprovada; fluxo da Mente; lição; publicacao.json concluída com publicar_em, outra com
    # agendamento_cancelado_em e sem publicar_em, outra `falhou`. Confere o conjunto exato de chaves e origem="retroativo" em todas.

def test_duas_vezes_da_o_mesmo_resultado(db, tmp_path):
    n1 = preencher(db, runs, FUSO); antes = _linhas(db)
    assert preencher(db, runs, FUSO) == 0 and _linhas(db) == antes and n1 == len(antes)

def test_retroativo_nao_duplica_o_que_foi_gravado_ao_vivo(db, tmp_path): ...
    # enfileira pelo ControlPlaneService (marco ao vivo), conclui pelo caminho real ou grava o estado e o marco ao vivo
    # equivalente; preencher não acrescenta linha para essas chaves, e a linha ao vivo mantém origem="ao_vivo"

def test_publicacao_com_agendamento_cancelado_entra_como_agendada(db, tmp_path): ...   # com o evento: título com a data original; sem o evento: "agendado no YouTube"
def test_datas_em_formatos_misturados_viram_instante(db, tmp_path): ...   # created_at sem microssegundos, atualizado_em com Z
def test_linha_ilegivel_e_pulada(db, tmp_path): ...
def test_uma_vez_grava_a_marca_e_nao_repete(db, tmp_path):
    assert preencher_uma_vez(db, runs, FUSO) is not None
    assert preencher_uma_vez(db, runs, FUSO) is None
def test_falha_no_meio_nao_grava_a_marca(db, tmp_path, monkeypatch): ...
def test_create_app_preenche_e_sobe_mesmo_com_erro(services, monkeypatch): ...
```

- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Passa; `uv run pytest tests/api -q` mantém o resultado de antes.
- [ ] **Step 5: Commit** `feat: preenchimento do passado do diario de atividades`

---

### Task 9: Rotas da linha do tempo

**Files:**
- Create: `src/forge/api/routes/atividades.py`
- Modify: `src/forge/api/app.py`
- Test: `tests/api/test_atividades.py`

**Interfaces:**
- Consumes: `AtividadesRepository` (Tarefa 1), `exigir_canal`.
- Produces:

`GET /api/canais/{canal_id}/atividades` — parâmetros: `antes: int | None`, `depois: int | None` (os dois juntos: 422), `limite: int = 50` (1 a 200), `categoria: list[Categoria]` (repetível), `ator: Ator | None`, `de` e `ate` (`YYYY-MM-DD`, dias locais no fuso `mente_canal_fuso`, ambos inclusivos). Resposta:

```json
{"itens": [{"id": 12, "chave": "...", "tipo": "video.concluido", "categoria": "producao", "ator": "mente",
            "conta_id": null, "run_id": "...", "sessao_id": null, "fluxo_id": "padrao", "versao": null,
            "titulo": "Vídeo longo concluído", "detalhe": {"texto": "...", "notas": ["..."]},
            "estado": "ok", "ocorrido_em": "2026-12-04T14:00:00.000000+00:00", "origem": "ao_vivo"}],
 "proximo": 7}
```

`proximo` é o `id` do último item quando a página veio cheia (para `antes=`), senão `null`. Com `depois`, `proximo` é sempre `null`.

`GET /api/canais/{canal_id}/atividades/resumo?de=&ate=` — `de` e `ate` obrigatórios, no máximo 92 dias (senão 422 `periodo_invalido`, também quando `ate < de`). Resposta, um item por dia local do período, do mais antigo ao mais novo, inclusive dias sem nada:

```json
{"fuso": "America/Sao_Paulo",
 "dias": [{"dia": "2026-12-04", "tipos": {"video.criado": 2, "decisao.aprovada": 1},
           "videos": {"concluidos": 2, "falhas": 1}}]}
```

`tipos` conta marcos de `atividades` pelo dia local de `ocorrido_em`. `videos` conta execuções de `runs` pelo dia local de `created_at` e estado final (`execucoes_do_periodo`). O agrupamento por dia é feito em Python (`astimezone(fuso).date()`).

- [ ] **Step 1: Testes que falham** (`client`, `services`, `autenticar` de `tests/api/conftest.py`; marcos inseridos com `registrar`)

```python
def test_lista_devolve_os_marcos_do_canal_em_ordem(client, services): ...
def test_paginacao_antes_e_proximo(client, services): ...          # 5 marcos, limite=2: três páginas, sem repetir nem pular
def test_depois_traz_so_o_que_chegou(client, services): ...
def test_antes_e_depois_juntos_da_422(client): ...
def test_filtros_categoria_repetida_ator_e_periodo(client, services): ...
def test_periodo_usa_o_dia_local(client, services):
    # marco às 2026-12-05T02:30Z (23:30 de 04/12 em São Paulo): de=ate=2026-12-04 o traz; de=ate=2026-12-05 não
def test_outro_canal_nao_aparece_e_sem_acesso_e_404(client, services): ...
def test_limite_acima_de_200_da_422(client): ...
def test_resumo_por_dia_local_com_dias_vazios(client, services): ...
def test_resumo_conta_videos_por_criacao_e_estado_final(client, services): ...
def test_resumo_periodo_longo_ou_invertido_da_422(client): ...
```

- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar e registrar o roteador em `create_app` (`prefix="/api"`).
- [ ] **Step 4:** Passa.
- [ ] **Step 5: Commit** `feat: rotas da linha do tempo do canal`

---

### Task 10: Ferramenta `linha_do_tempo` da Mente

**Files:**
- Modify: `src/forge/services/mente_canal_ferramentas.py`
- Test: `tests/services/test_mente_canal_ferramentas.py`

**Interfaces:**
- Consumes: `AtividadesRepository.listar`.
- Produces: ferramenta `linha_do_tempo`, entrada `EntradaLinhaDoTempo(desde: date | None, ate: date | None, categoria: Categoria | None, limite: int = 20 (1 a 50))`, com o validador de ordem das datas no estilo de `_Periodo`. Saída: `{"marcos": [{"tipo", "ocorrido_em", "ator", "titulo", "texto", "run_id", "sessao_id", "fluxo_id", "versao"}], "fuso": "..."}`, mais recentes primeiro. `texto` é `detalhe["texto"]`. `desde` e `ate` são dias locais inclusivos no fuso `mente_canal_fuso`.

Entra na `lista` base de `montar_ferramentas` (antes do `if not pausada`), com `repo.db`, e em `PEDIDO_VIDEO`. Não entra em `ESCRITA`. Descrição: o que devolve, os filtros, "Não gasta cota." e `AVISO_DADOS`. O fuso chega por onde as outras ferramentas base já recebem configuração; se nenhuma recebe, acrescente um parâmetro nomeado opcional `fuso: ZoneInfo = ZoneInfo("America/Sao_Paulo")` a `montar_ferramentas` e passe `ZoneInfo(settings.mente_canal_fuso)` no chamador real.

- [ ] **Step 1: Testes que falham** — a ferramenta existe em todo tipo de sessão, pausada ou não, inclusive `pedido_video` (atualize os conjuntos exatos `LEITURA` e `PEDIDO_VIDEO_FERRAMENTAS` do arquivo de teste); devolve só marcos do canal da sessão; filtro por categoria e por período local; `limite=0` e `limite=51` viram passo `erro`; `ate` antes de `desde` vira erro; `AVISO_DADOS in fs["linha_do_tempo"].descricao`; não está em `ESCRITA`.
- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** `uv run pytest tests/services/test_mente_canal_ferramentas.py tests/services/test_mente_canal.py -q` passa.
- [ ] **Step 5: Commit** `feat: ferramenta linha_do_tempo da mente`

---

### Task 11: Painel — dados e funções puras

**Files:**
- Create: `web/lib/atividades.ts`, `web/lib/atividades.test.ts`
- Modify: `web/components/graficos/filtros-painel.tsx`, `web/components/graficos/tabela-filtros.test.tsx`, `web/app/globals.css`, `web/components/graficos/grafico-colunas.tsx`, `web/components/graficos/grafico-colunas.test.tsx`, `web/components/graficos/grafico-linha.tsx`, `web/components/graficos/grafico-linha.test.tsx`, `web/components/graficos/galeria.test.tsx` (se usar `destaque`), `CLAUDE.md` (se citar `destaque.chave`)

**Interfaces:**
- Consumes: `studioRequest` de `web/lib/api.ts`; o padrão `FontesMente`/`consulta` de `web/lib/mente.ts`.
- Produces:

```ts
export type Categoria = "producao" | "publicacao" | "mente" | "decisao" | "fluxo" | "estudo";
export type Ator = "criador" | "mente" | "sistema";
export interface Marco { id: number; chave: string; tipo: string; categoria: Categoria; ator: Ator | null; conta_id: string | null;
  run_id: string | null; sessao_id: string | null; fluxo_id: string | null; versao: string | null; titulo: string;
  detalhe: { texto?: string | null; notas?: string[]; [k: string]: unknown }; estado: "ok" | "falha" | "atencao" | null;
  ocorrido_em: string; origem: "ao_vivo" | "retroativo" }
export interface PaginaMarcos { itens: Marco[]; proximo: number | null }
export interface DiaResumo { dia: string; tipos: Record<string, number>; videos: { concluidos: number; falhas: number } }
export interface ResumoAtividades { fuso: string; dias: DiaResumo[] }
export interface FiltroMarcos { antes?: number; depois?: number; limite?: number; categorias?: Categoria[]; ator?: Ator; de?: string; ate?: string }
export interface FontesAtividades { lista(canal: string, filtro: FiltroMarcos): Promise<PaginaMarcos>; resumo(canal: string, de: string, ate: string): Promise<ResumoAtividades> }
export const fontesAtividades: FontesAtividades;

export interface LinhaMarco { chave: string; marcos: Marco[]; titulo: string; texto: string | null; notas: string[] }   // 1 marco ou um grupo
export function fundirGemeos(marcos: Marco[]): Marco[];
export function agruparVizinhos(marcos: Marco[]): LinhaMarco[];
export function agruparPorDia(linhas: LinhaMarco[], fuso: string): { dia: string; linhas: LinhaMarco[] }[];
export function juntarMarcos(atuais: Marco[], novos: Marco[]): Marco[];      // une por id e ordena por (ocorrido_em desc, id desc)
export function tituloDoDia(dia: string, hoje: string): string;              // "Hoje · sexta, 4 de dezembro", "Ontem · ...", senão "quarta, 2 de dezembro"
export function resumoDoDia(resumo: DiaResumo | undefined): string;          // "2 vídeos criados · 2 concluídos · 1 falha · 1 envio ao YouTube · 1 decisão"
export function diaLocal(iso: string, fuso: string): string;                 // "YYYY-MM-DD"
export function horaLocal(iso: string, fuso: string): string;                // "HH:MM"
export function destinoDoMarco(canal: string, marco: Marco): string | null;  // link da linha
export const ROTULO_CATEGORIA: Record<Categoria, string>;                    // "Produção", "Publicação", "Mente", "Decisão", "Fluxo", "Estudos"
export const ROTULO_ATOR: Record<Ator, string>;                              // "Você", "Mente", "Sistema"
export const ROTULO_ESTADO: Record<"ok" | "falha" | "atencao", string>;      // "Concluído", "Falhou", "Atenção"
```

Regras das funções puras:

- `fundirGemeos`: tira da lista todo `pauta.aprovada` e `shorts.proposta_aprovada` cujo `run_id` não é nulo e aparece num `video.criado` da mesma lista.
- `agruparVizinhos`: recebe a lista já ordenada (mais recente primeiro). Marcos vizinhos do mesmo `tipo` e do mesmo `ator`, cada um a no máximo 5 minutos do anterior, viram uma linha. Linha de um marco: `titulo`, `texto` e `notas` do marco. Linha de grupo: `titulo` do plural da tabela abaixo (tipo sem plural: `"{n} × {titulo}"`), `texto` = os textos distintos não vazios unidos por `" · "`, `notas` = `[]` (o intervalo "entre HH:MM e HH:MM" é montado pela tela a partir de `marcos`, porque depende do fuso).
- Plurais: `video.criado` → `"{n} vídeos entraram na fila"`; `video.concluido` → `"{n} vídeos concluídos"`; `video.falhou` → `"{n} vídeos falharam"`; `referencia.adicionada` → `"{n} canais de referência adicionados"`; `decisao.aprovada` → `"{n} decisões aprovadas"`; `decisao.dispensada` → `"{n} avisos dispensados"`; `licao.registrada` → `"{n} lições registradas"`; `shorts.proposta_aprovada` → `"{n} propostas de Short aprovadas"`; `shorts.proposta_descartada` → `"{n} propostas de Short descartadas"`.
- `resumoDoDia`: partes na ordem vídeos criados (`video.criado`), concluídos (`videos.concluidos`), falhas (`videos.falhas`), envios ao YouTube (`publicacao.enviada` + `publicacao.agendada`), decisões (`decisao.aprovada` + `.recusada` + `.dispensada`); parte com zero some; singular e plural corretos; nada a mostrar devolve `""`.
- `destinoDoMarco`, nesta ordem (decisão 18): categoria `decisao` → `/canais/{canal}/mente?aba=decisoes`; `fluxo` → `/canais/{canal}/mente?aba=experimentos`; `estudo` → `/canais/{canal}/mente?aba=estudos`; categoria `mente` com `sessao_id` → `/canais/{canal}/mente?aba=log&sessao={id}`; senão `run_id` → a página da execução (confira no painel qual é a rota real e use-a); senão `null`. Confira como a página da Mente lê a aba (parâmetro ou estado); se ela não lê a URL, o destino é só `/canais/{canal}/mente`, e isso vai no relatório.
- Datas sempre com `Intl.DateTimeFormat("pt-BR", { timeZone: fuso, ... })`.

`FiltrosPainel`: `OpcaoFiltro` ganha `cor?: string`. Num filtro `segmentado`, opção com `cor` mostra uma bolinha de 8 px dessa cor antes do rótulo (`<span className="filtro-ponto" style={{ background: cor }} aria-hidden="true" />`). Texto do rótulo continua em token de texto.

Três sobras da revisão final da base de gráficos (Projeto 1), que entram aqui porque esta tarefa já mexe na base:

- `GraficoColunas`: a prop `destaque` passa de `{ chave, texto }` para `{ id, texto }` (a coluna já é identificada por `Coluna.id`). Atualize todos os usos.
- `GraficoLinha`: depois de Escape (ou de perder o foco) a mira fica sem posição, e a próxima seta para a direita cai no segundo ponto. Com a mira sem posição, `ArrowRight` e `Home` vão ao primeiro ponto, `ArrowLeft` e `End` ao último. Teste: Escape, depois `ArrowRight`, mostra o primeiro ponto.
- Foco itinerante num gráfico real: em `grafico-colunas.test.tsx`, um teste que foca a primeira coluna, manda `ArrowRight` e confere que `document.activeElement` é a segunda coluna e que a dica mostra o valor dela; `End` vai à última.

`globals.css`, em `:root`: tintas de categoria que apontam para tintas já validadas — `--cat-producao: var(--e-imagens); --cat-publicacao: var(--e-audio); --cat-mente: var(--e-roteiro); --cat-decisao: var(--mark); --cat-fluxo: var(--e-pesquisa); --cat-estudo: var(--e-pesquisa);`.

- [ ] **Step 1: Testes que falham** — `web/lib/atividades.test.ts`:

```ts
it("fundirGemeos esconde a pauta quando o vídeo criado da mesma execução está na lista", ...)
it("fundirGemeos mantém a pauta sem execução ou sem o vídeo criado", ...)
it("agruparVizinhos junta mesmo tipo e autor dentro de 5 minutos", ...)     // 3 referências em 16:51, 16:53, 16:54 → 1 linha "3 canais de referência adicionados"
it("agruparVizinhos não junta autores diferentes, tipos diferentes nem intervalo de 6 minutos", ...)
it("agruparVizinhos encadeia: 0, 4 e 8 minutos ficam no mesmo grupo", ...)
it("agruparPorDia usa o fuso: 02:30Z cai no dia anterior em São Paulo", ...)
it("juntarMarcos une por id e mantém a ordem do tempo", ...)
it("resumoDoDia monta as partes com singular e plural e some com as vazias", ...)
it("tituloDoDia fala Hoje, Ontem e o dia da semana", ...)
it("destinoDoMarco aponta execução, sessão, decisões, fluxo e estudos", ...)
it("fontesAtividades.lista monta a consulta com categorias repetidas", ...)   // vi.stubGlobal("fetch")
```

e, em `tabela-filtros.test.tsx`, opção com `cor` desenha a bolinha e opção sem `cor` não.

- [ ] **Step 2:** `npx vitest run lib/atividades.test.ts components/graficos/tabela-filtros.test.tsx` falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Passa; `npx tsc --noEmit` sem erro novo.
- [ ] **Step 5: Commit** `feat(web): dados e agrupamento da linha do tempo`

---

### Task 12: Painel — a tela

**Files:**
- Create: `web/components/linha-do-tempo.tsx`, `web/components/linha-do-tempo.test.tsx`, `web/app/canais/[canal]/linha-do-tempo/page.tsx`
- Modify: `web/components/sidebar.tsx`, `web/components/sessao-studio.tsx`, `web/components/icons.tsx` (só se faltar ícone), `web/app/globals.css`

**Interfaces:**
- Consumes: tudo de `web/lib/atividades.ts` (Tarefa 11); `PainelGrafico`, `GraficoColunas`, `FiltrosPainel`, `TabelaDados` de `web/components/graficos` (leia as props reais).
- Produces: `export function LinhaDoTempo({ canal, fontes = fontesAtividades, agora = () => new Date() }: { canal: string; fontes?: FontesAtividades; agora?: () => Date })`.

Tela, de cima para baixo, conforme a tela-modelo (abra o HTML e siga a hierarquia e o espaçamento dela, com os tokens do painel):

1. Cabeçalho: título "Linha do tempo", subtítulo de uma linha ("O que o Forge Studio fez neste canal, em ordem."), e o estado da atualização ("Ao vivo" enquanto a última consulta deu certo; "Sem atualização" com a mensagem quando falhou).
2. `FiltrosPainel` numa linha: Período (`selecao`: "Últimos 7 dias", "Últimos 14 dias" (padrão), "Últimos 30 dias", "Últimos 90 dias"), Tipo (`segmentado` com bolinha: Tudo, Produção, Publicação, Mente, Decisões, "Estudos e fluxos" = categorias `fluxo` + `estudo`), Autor (`segmentado`: Todos, Você, Mente).
3. `PainelGrafico` "Vídeos gerados por dia" com `GraficoColunas` de duas séries empilhadas (Concluído em `var(--mark)`, Falhou em `var(--mark-crit)`), uma coluna por dia do período vinda de `/resumo`; legenda; `fonte` "execuções do canal (data de criação, estado final)"; `nota` "{n} vídeos em {d} dias · {f} falhas" (singular e plural); `tabela` gêmea com dia, concluídos e falhas; período sem nenhum vídeo usa `vazio` com "Nenhum vídeo gerado no período". O gráfico não muda com os filtros de Tipo e Autor, só com o Período.
4. Blocos por dia (`agruparPorDia` sobre `agruparVizinhos(fundirGemeos(marcos))`): cabeçalho com `tituloDoDia` e, à direita, `resumoDoDia` do dia; depois a lista (`<ol>`).
5. Cada linha: hora (`horaLocal` do marco mais recente da linha), trilho com a bolinha na tinta da categoria, corpo (rótulo da categoria em caixa alta e `titulo`; abaixo `texto` e as `notas` unidas por " · "; num grupo, o intervalo "entre HH:MM e HH:MM"), e à direita o estado (`ROTULO_ESTADO`, com classe por estado) e o autor (`ROTULO_ATOR`; sem ator, nada). Marco retroativo sem ator não inventa autor.
6. A linha inteira é um link quando `destinoDoMarco` devolve destino (grupo usa o primeiro marco); sem destino é texto.
7. "Carregar mais" quando `proximo` não é nulo: pede `antes=proximo` e acrescenta.
8. Estados: carregando na primeira leitura; erro com a mensagem e "Tentar de novo"; vazio "Nada aconteceu neste período." (com filtro ativo: "Nenhum marco com estes filtros.").

Comportamento:

- Ao montar e a cada mudança de filtro: `lista(canal, { limite: 50, categorias, ator, de, ate })` e `resumo(canal, de, ate)`; `de` e `ate` são dias locais calculados de `agora()` no fuso devolvido pelo resumo (primeira leitura: `America/Sao_Paulo`).
- A cada 15 s (`setInterval`, limpo no desmontar e ao mudar filtro): `lista(canal, { depois: <maior id carregado>, ...filtros })` e `juntarMarcos`; a cada 4 consultas, relê também o resumo. Sem marco carregado, a consulta periódica repete a leitura inicial.
- Resposta atrasada de um filtro antigo nunca sobrescreve o estado do filtro atual (contador de pedido, como em `web/components/mente.tsx`).
- Falha da consulta periódica não apaga a lista: muda só o estado "Sem atualização".

Barra lateral: entrada "Linha do tempo" no grupo Acompanhar, `data-screen="linha-do-tempo"`, ícone existente (`IconHistory` ou o mais próximo). Nova flag `linhaDoTempoAtiva` em `Sidebar`, passada por `sessao-studio.tsx` (`pathname === base + "/linha-do-tempo"`), e incluída na negação de `insightsAtivo`.

CSS novo em `globals.css`, seção `/* Linha do tempo */`, classes `.linha-tempo-*`: grade da linha `52px 22px 1fr auto`; em até 560 px de largura vira 3 colunas e estado e autor descem para baixo do corpo. Texto sempre em token de texto; cor de categoria só na bolinha.

- [ ] **Step 1: Testes que falham** — `web/components/linha-do-tempo.test.tsx`, com `fontes` falsas (`vi.fn`) e `agora` fixo em `2026-12-04T15:00:00Z`:

```tsx
it("mostra os marcos agrupados por dia com o resumo do dia", ...)
it("junta vizinhos e mostra o intervalo do grupo", ...)
it("esconde a pauta gêmea do vídeo criado", ...)
it("filtro de tipo pede as categorias certas (Estudos e fluxos pede duas)", ...)
it("filtro de autor e de período refazem a leitura com os parâmetros certos", ...)
it("o gráfico tem uma coluna por dia e a tabela gêmea", ...)
it("Carregar mais pede antes=proximo e acrescenta sem repetir", ...)
it("a cada 15 s pede depois=<maior id> e põe o marco novo no topo", ...)     // vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] })
it("falha na consulta periódica mantém a lista e avisa", ...)
it("resposta atrasada de um filtro antigo é ignorada", ...)
it("linha com execução é link; linha sem destino não é", ...)
it("estado vazio e estado de erro com Tentar de novo", ...)
it("marco sem ator não mostra autor", ...)
```

- [ ] **Step 2:** `npx vitest run components/linha-do-tempo.test.tsx` falha.
- [ ] **Step 3:** Implementar componente, página (no molde de `web/app/canais/[canal]/mente/page.tsx`), barra lateral e CSS.
- [ ] **Step 4:** Passa; `npx vitest run` inteiro passa; `npm run lint` e `npx tsc --noEmit` sem problema novo.
- [ ] **Step 5: Commit** `feat(web): pagina linha do tempo do canal`

---

### Task 13: Documentação e portões finais

**Files:**
- Modify: `CLAUDE.md`

- [ ] **Step 1:** Em `CLAUDE.md`, nova subseção `### Linha do tempo do canal` depois de "Gráficos do painel": o diário `atividades` (v17) e a regra de escrita (mesma conexão, `SAVEPOINT`, nunca derruba a ação, sem canal não grava); os construtores puros em `domain/atividade.py` como única fonte de título e chave; a tabela de pontos de escrita por família (função e tipo); as decisões deste plano que mudam o comportamento esperado (chave de concluído com instante, ator = quem pediu, órfãos viram falha, dois marcos por ação e `fundirGemeos`); o preenchimento do passado e a marca `atividades_retroativas`, com os limites (o que não é reconstruído); as rotas com parâmetros e erros; a ferramenta `linha_do_tempo`; a tela (filtros, gráfico lendo `runs`, agrupamento de 5 minutos, consulta a cada 15 s). Denso, no estilo das seções vizinhas. Atualize também a frase do topo da seção da Mente que lista ferramentas de leitura, se ela enumerar.
- [ ] **Step 2:** `uv run pytest -q` — só as 2 falhas antigas nomeadas em Global Constraints.
- [ ] **Step 3:** De `web/`: `npx vitest run`, `npm run lint`, `npx tsc --noEmit` — sem falha, erro ou aviso novo.
- [ ] **Step 4: Commit** `docs: linha do tempo do canal`

---

### Aceite visual (quem conduz o plano, não um subagente)

A spec pede cada tela aberta no painel de verdade, com os dados do canal, conferida contra a tela-modelo. Depois da Tarefa 12:

- Trabalhar sobre uma **cópia** do banco de produção, nunca o real: subir a API desta worktree migra o banco para a v17 e roda as varreduras de órfãos, e a produção ainda roda o código da v16.
- `FORGE_MENTE_CANAL_AGENDADOR=false` e nenhum worker: uma Mente ativa na cópia rodaria um ciclo pago.
- Conferir a página Linha do tempo (filtros, gráfico, agrupamento, links, "Carregar mais") e, de passagem, os dois pontos do Projeto 1 que ficaram sem conferência: foco itinerante e anel de foco num navegador de verdade, e a evolução diária em Vídeos e insights.
- O que não der para abrir (sessão do Google, por exemplo) é dito ao criador como não conferido.


---

### Decisões tomadas durante a execução (2026-12-04)

Decisões que mudam ou completam o texto deste plano, tomadas por quem conduziu a execução. Cada uma diz o custo se estiver errada.

1. **Testes listados só pelo nome são contrato.** O implementador escreve cada um com as asserções descritas; o revisor de cada tarefa recusa teste vazio. Custo: nenhum além de testes mais longos.
2. **`registrar` não deixa erro de serialização escapar.** Os valores da linha são montados antes do `SAVEPOINT`, o `detalhe` vai com `json.dumps(..., default=str)` e `TypeError`/`ValueError` viram o log `atividade_nao_registrada`. Custo: um valor estranho num construtor vira texto em vez de falhar alto.
3. **Plurais corretos para 1** ("1 ferramenta usada", "1 vídeo", "1 view", "1 imagem"), no lugar dos textos literais do plano. Custo: um helper.
4. **Construtores toleram dado gravado.** Duração de sessão negativa ou com datas mistas omite a nota; `publicar_em` ilegível vira "agendado no YouTube"; tipo ou par de decisão fora da tabela ganha título neutro. Só `acao`/`resultado` desconhecidos levantam (erro de programação). Custo: título menos preciso para um dado ruim.
5. **`dados_da_execucao` é tolerante em si** (devolve `None` com o log `atividade_execucao_ilegivel`), em vez de cada chamador se proteger. Custo: execução com linha corrompida perde o marco, com log.
6. **Execuções importadas entram no preenchimento** com publicações, lotes de Shorts e comandos; só os marcos `video.*` ficam de fora (decisão 10 vale só para eles). Os pontos ao vivo já gravavam esses marcos. Custo: execução importada aparece sem a linha "entrou na fila", que é a verdade do histórico importado.
7. **Tolerância do preenchimento é por marco** (uma resolução de decisão ilegível não derruba a criação da mesma linha), com guarda `Path(run_id).name == run_id` e uma leitura por arquivo. Custo: nenhum.
8. **`listar(depois=)` devolve os `limite` mais antigos depois do id**, apresentados do mais novo ao mais antigo, para a consulta periódica não perder linhas. Custo: uma rajada grande chega em várias consultas.
9. **A ferramenta `linha_do_tempo` cabe no limite de saída**: corta `texto` em 300 e `titulo` em 120 e tira os marcos mais antigos até o JSON ficar em 7000 caracteres, com `listados` e `cortados`. Custo: dois campos a mais na saída.
10. **A página da Mente lê `?aba=` e `?sessao=`** ao montar, para os links da linha do tempo abrirem a aba certa. Custo: mudança pequena no estado das abas.
11. **`--cat-fluxo` e `--cat-estudo` compartilham a tinta**, porque o filtro junta as duas categorias numa opção. Custo: nenhum.
12. **Decisão 4 (órfãos viram falha) vale para lotes de Shorts e sessões da Mente.** A recuperação de execuções interrompe etapas e não encerra a execução, então não grava marco. Custo: execução interrompida fica sem linha até concluir ou falhar.
13. **`GraficoColunas` ganhou `unidadeSingular`** (achado do aceite visual: "1 vídeos"). Custo: uma prop opcional.
14. **A consulta periódica descarta o que está abaixo da borda carregada** enquanto há mais páginas, e usa um cursor próprio (o maior id já devolvido por qualquer leitura), para o preenchimento do passado não abrir buracos nos dias antigos nem travar a consulta. Custo: um marco ao vivo carimbado antes da borda só aparece em "Carregar mais".
15. **Cabeçalho do dia conta concluídos e falhas pelos marcos** (dia da conclusão), não pelas execuções (dia da criação); o gráfico continua nas execuções. Custo: nenhum.
16. **O preenchimento não grava a marca quando nada entrou por falha de escrita** (log `atividades_retroativas_incompleto`), para a próxima subida tentar de novo; sessão sem nenhuma data legível é pulada. Custo: um aviso por subida enquanto a falha persistir.

### Pendências deixadas pela revisão final (2026-12-04)

Antes do Projeto 3:
- **Helper único para montar e gravar o marco** (`registrar_marco(alvo, construir)`, montando e gravando sob um só `try`). Hoje a montagem fica fora da proteção de `registrar` na maioria dos pontos de escrita; a revisão final verificou que nenhuma entrada real faz um construtor levantar, mas a garantia depende de cada chamador.

Aceitas como estão (casos estreitos):
- Publicação preenchida cujo agendamento foi cancelado depois aparece no instante do cancelamento.
- Safari antigo pode não ler microssegundos nas datas ISO.
- Primeira página usa São Paulo antes de `/resumo` devolver o fuso configurado.
- "Carregar mais" pode passar o cursor por cima de linhas ao vivo se a API reiniciar com a página aberta.
- Falha parcial de escrita no preenchimento (com algum marco gravado) ainda grava a marca; apagar a linha de `atividades_retroativas` e reiniciar refaz o preenchimento.

### Aceite visual (feito em 2026-12-04)

Sobre cópia do banco de produção (backup somente leitura), API da worktree com o agendador da Mente desligado e sem worker, em duas rodadas.

Primeira rodada (código até `d6bbd65`): o preenchimento gerou 112 marcos sem linha ignorada; capturas da linha do tempo no desktop e a 390 px (sem rolagem lateral); foco itinerante e anel de foco do gráfico num navegador de verdade; `?aba=decisoes` abre a aba certa da Mente; a evolução diária de Vídeos e insights aparece com dados reais. Abrir Vídeos e insights disparou a atualização do catálogo e do relatório pela credencial do canal gravada na cópia: chamadas reais de leitura à Data API e ao Analytics, nada escrito no YouTube. Para as próximas conferências, a credencial da cópia é apagada antes de subir a API.

Segunda rodada (código em `7240a6d`, depois da correção final, credencial apagada da cópia): período de 90 dias com mais de uma página; um marco antigo inserido na cópia com id alto não entra na lista pela consulta periódica (a lista fica igual) e o cursor avança (`depois` 112, 113, 114); um marco novo aparece no topo na consulta seguinte; "Carregar mais" até o fim traz o marco antigo uma vez, sem linha repetida; cada filtro de Tipo e de Autor pede os parâmetros certos (`categoria=fluxo&categoria=estudo` em "Estudos e fluxos") e mostra só as categorias pedidas; os links de execução, decisões, experimentos, estudos e sessão abrem o destino certo (a sessão abre a aba Log).

O painel só tem tema escuro, então não há tema claro a conferir. O 404 no console é o `favicon.ico`, que o painel nunca teve. Não conferido: leitor de tela.
