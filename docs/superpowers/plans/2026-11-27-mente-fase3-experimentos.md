# Mente do canal, Fase 3: Experimentos — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fluxos de geração ganham versão e estado por canal (`experimental` → `aprovado` ↔ `rebaixado`), um placar que compara os vídeos de cada versão com a mediana do canal, a ferramenta `criar_fluxo` da Mente (nasce experimental) e a aba Experimentos, onde só o criador aprova ou rebaixa.

**Architecture:** A versão de um fluxo é o hash das instruções (`versao_fluxo`), derivado também do snapshot de cada run, então runs antigas já têm versão sem migrar dado. Estado, origem e decisões vivem em `mente_canal_fluxo_versoes` (linha ausente = `experimental`). O placar é cálculo puro sobre duas tabelas de cache (`mente_canal_janelas`: views e % assistido em D+7/D+28; `mente_canal_formatos_video`: duração e formato) preenchidas por `atualizar_janelas`, chamada pela ferramenta `atualizar_placar` ou pelo botão da aba. Nenhuma ferramenta promove, rebaixa ou altera instruções.

**Tech Stack:** Python 3.12, pydantic v2, SQLite (migrações em `repositories/migrations.py`), FastAPI, LangGraph (laço da Mente já existente), Next.js + Vitest no painel.

**Spec:** [docs/superpowers/specs/2026-11-26-mente-do-canal-design.md](../specs/2026-11-26-mente-do-canal-design.md) — seções "Fluxos: estados e versões", "Regras invioláveis", "Fases › Fase 3".

## Global Constraints

- Prefixo `mente_canal` em tabelas, módulos, settings (`FORGE_MENTE_CANAL_*`) e eventos novos; nunca `mente_*` puro (o branch `feat/mente-fase-4` é dono dele).
- Migração nova é v13 (`_upgrade_v12_to_v13`, chave `12` em `MIGRATIONS`), no padrão das anteriores.
- Português em nomes de domínio e logs; `structlog` com `key=value`, nunca f-string em log.
- Testes com modelo falso e sem rede; leitores/fonte de janelas entram por injeção.
- Estados de versão exatamente: `experimental`, `aprovado`, `rebaixado`. Linha ausente = `experimental`.
- Só o criador muda estado (rotas da API). Nenhuma ferramenta da Mente promove, rebaixa ou altera instruções de fluxo existente; `criar_fluxo` cria fluxo novo, que nasce `experimental` com `origem='mente'`.
- Nenhuma ferramenta escreve em `skills/` ou `prompts/`. A voz (`skills/canal.md`) não é variável de experimento: quem a guarda é o revisor do pipeline, que carrega `canal.md`; a Fase 3 não acrescenta filtro de texto às instruções, e o prompt do sistema diz que a voz é fixa.
- Mente pausada: sem `criar_fluxo` e sem `atualizar_placar`. `placar_experimentos` e `listar_fluxos` seguem oferecidas.
- Confiança do placar limitada pela amostra com `limitar_confianca` (menos de 3 = `baixa`; 3 a 5 = no máximo `media`; `alta` com 6 ou mais).
- Comparação sempre dentro do mesmo formato (`longo` com `longo`, `short` com `short`), como o outlier da Fase 2. Mediana do canal com menos de 3 vídeos no formato e janela = sem base (`None`).
- Janelas no fuso dos insights (`insights_canal.FUSO`, America/Los_Angeles): início = data de publicação nesse fuso, fim = início + n − 1; só se lê janela com fim < hoje − 3 dias (atraso do Analytics) e os totais lidos valem como finais. Decisão 12 (depois do teste ao vivo): o Analytics omite dias sem view, então exigir todos os dias deixava vídeo pequeno pendente para sempre.
- Toda rota sob `exigir_canal`; escrita exige origem do Studio (middleware existente).
- Texto vindo do YouTube que volta ao modelo leva `AVISO_DADOS` e passa por `LIMITE_SAIDA`.

## Decisões deste plano (rulings)

1. **Versão = hash.** `versao_fluxo(instrucoes)` = primeiros 12 hex do sha256 de `(instrucoes or "").strip()`. A spec aceita "(id, versao) ou hash das instruções". Fluxo personalizado já é imutável (só há GET/POST em `/fluxos-geracao`), então cada id personalizado tem uma versão; um embutido cujo texto mude no código ganha versão nova e a antiga continua no placar pelas runs antigas. `FluxoGeracao.versao` é `@property` (não campo): `model_dump` não muda e snapshots antigos (`extra="forbid"`) continuam válidos.
2. **Run sem `fluxo_geracao` no snapshot** = fluxo `padrao`, versão `versao_fluxo(None)`.
3. **Transições:** `aprovar` aceita `experimental` e `rebaixado`; `rebaixar` aceita `experimental` e `aprovado` (descartar um experimento é rebaixar). Rebaixar exige motivo (1–500 caracteres); aprovar aceita motivo opcional. Outra transição = `TransicaoInvalida` (409 `transicao_invalida`).
4. **Proposta de promoção como item da fila de decisões fica para a Fase 4** (a fila nasce lá). Na Fase 3 a Mente recomenda promoção no relatório, com os números do placar.
5. **Placar da Visão geral fica para a Fase 4** junto com Decisões; na Fase 3 o placar vive na aba Experimentos.
6. **Estado não aparece no formulário de vídeo nem no Board** nesta fase: os fluxos da Mente aparecem lá como qualquer fluxo do canal (é assim que o criador roda um experimento antes da Fase 4).
7. **Limite de experimentos da Mente:** `criar_fluxo` recusa (`limite_experimentos`) quando o canal já tem `FORGE_MENTE_CANAL_MAX_FLUXOS_EXPERIMENTAIS` (padrão 3) versões `origem='mente'` em `experimental`. Sem isso a lista de fluxos do Board enche.
8. **Formato dos vídeos do canal:** run do forge usa o formato do snapshot; vídeo do catálogo sem run usa `mente_canal_formatos_video`, preenchida por `videos.list` (1 unidade por até 50 ids, contada em `mente_canal_cota` e no `Orcamento` da sessão quando houver) com `formato_por_duracao` da Fase 2.
9. **Medição manual** (`video/desempenho.json`) entra em `mente_canal_janelas` com `origem='manual'` só quando não há linha `analytics` para a janela; analytics sobrescreve manual, nunca o contrário (mesma preferência de `incluir_manuais`).
10. **Lição aplicada:** `criar_fluxo` aceita ids de lições; cada lição citada ganha em `aplicacoes_json` `{"tipo": "fluxo", "fluxo_id", "versao", "sessao_id", "em"}` — a ponte "estudei → apliquei" da spec. A aba Estudos mostra onde a lição foi aplicada.
11. **`atualizar_janelas` lê no máximo `FORGE_MENTE_CANAL_MAX_JANELAS_ATUALIZACAO` (padrão 20) janelas por chamada**, da publicação mais antiga para a mais nova; a resposta diz quantas ficaram pendentes. A rota do painel roda síncrona com esse teto.

## Review Focus

1. **Snapshot antigo sem `fluxo_geracao`, ou com fluxo embutido cujo texto mudou** — a run conta para `padrao`/versão antiga, nunca some nem quebra a leitura (`ValidationError` em snapshot malformado vira log e a run é pulada). Teste em Task 2.
2. **Short derivado copia o fluxo do longo** — a mesma versão tem vídeos de dois formatos; o placar separa por formato e nunca mistura mediana de Short com a de longo. Teste em Task 1 (cálculo) e Task 2.
3. **Janela incompleta ou ainda aberta** (vídeo publicado ontem, Analytics atrasado) — nada é gravado e a janela fica pendente para a próxima atualização. Teste em Task 2.
4. **Duas decisões simultâneas** (duas abas aprovando/rebaixando) — a transição é conferida dentro da mesma transação `immediate` que grava estado e evento; a segunda vê o estado novo e recebe `TransicaoInvalida` se não couber. Teste em Task 1.
5. **Run sem vídeo publicado** (publicação falhou, `publicacao.json` ausente ou de outro canal) — conta em `runs` da versão, mas fica fora da amostra. Teste em Task 2.

---

### Task 1: Domínio, migração v13 e repositório

**Files:**
- Modify: `src/forge/domain/fluxo_geracao.py` (função `versao_fluxo`, property `FluxoGeracao.versao`)
- Create: `src/forge/domain/mente_canal_experimentos.py`
- Modify: `src/forge/domain/mente_canal.py` (`AcaoEvento` ganha `fluxo_aprovado`, `fluxo_rebaixado`)
- Modify: `src/forge/repositories/migrations.py`, `src/forge/repositories/schema.py` (lista de tabelas, se ela enumera)
- Create: `src/forge/repositories/mente_canal_experimentos.py`
- Modify: `src/forge/repositories/mente_canal_estudos.py` (`registrar_aplicacao`)
- Modify: `src/forge/infrastructure/config.py` (`mente_canal_max_fluxos_experimentais: int = 3`, `mente_canal_max_janelas_atualizacao: int = 20`, ambos `ge=1`)
- Test: `tests/domain/test_mente_canal_experimentos.py`, `tests/repositories/test_mente_canal_experimentos.py`

**Interfaces:**
- Produces (domain/fluxo_geracao.py): `versao_fluxo(instrucoes: str | None) -> str`; `FluxoGeracao.versao -> str` (property).
- Produces (domain/mente_canal_experimentos.py):
  - `EstadoFluxo = Literal["experimental", "aprovado", "rebaixado"]`; `OrigemFluxo = Literal["embutido", "criador", "mente"]`; `AcaoFluxo = Literal["aprovar", "rebaixar"]`.
  - `class TransicaoInvalida(ValueError)`.
  - `proximo_estado(atual: EstadoFluxo, acao: AcaoFluxo) -> EstadoFluxo`.
  - `class NovoFluxoMente(BaseModel)` (`extra="forbid"`): `nome: NomeFluxo`, `descricao: DescricaoFluxo`, `instrucoes: InstrucoesFluxo`, `raciocinio: str` (aparado, 1–2000), `licoes: list[int]` (máx. 10, padrão `[]`), `base_fluxo_id: FluxoId | None = None`.
  - `class VideoJanelas(BaseModel)`: `video_id: str`, `formato: Literal["longo","short"]`, `d7_views: int | None`, `d7_pct: float | None`, `d28_views: int | None`, `d28_pct: float | None`.
  - `calcular_placar(canal: list[VideoJanelas], por_versao: dict[tuple[str, str], list[str]]) -> list[dict]` — uma entrada por (fluxo_id, versao, formato) com pelo menos um vídeo conhecido: `{"fluxo_id", "versao", "formato", "videos": [video_id...], "d7": Bloco, "d28": Bloco, "confianca_maxima"}` onde `Bloco = {"amostra": int, "mediana": float|None, "mediana_canal": float|None, "razao": float|None, "pct_mediana": float|None}`. `mediana_canal` usa todos os vídeos do canal do formato com views na janela (mínimo 3, senão `None`); `razao = mediana / mediana_canal` arredondada a 2 casas; `confianca_maxima = limitar_confianca("alta", d7.amostra)`. Reusa `mediana` de `domain/mente_canal_estudos.py`.
- Produces (repositories/mente_canal_experimentos.py) `class ExperimentosRepository(db)`:
  - `versao(canal, fluxo_id, versao) -> dict | None`; `versoes(canal) -> list[dict]` (colunas da tabela, `licoes` já decodificado).
  - `criar_fluxo_mente(canal, fluxo: FluxoGeracao, *, sessao_id, raciocinio, licoes: list[int], base_fluxo_id, quando: datetime) -> None` — numa transação `immediate`: INSERT em `fluxos_geracao` (com `canal_id`), INSERT em `mente_canal_fluxo_versoes` (`estado='experimental'`, `origem='mente'`) e `registrar_aplicacao` de cada lição pela mesma conexão.
  - `decidir(canal, fluxo_id, versao, acao: AcaoFluxo, *, conta, motivo: str | None, origem_padrao: OrigemFluxo, quando) -> EstadoFluxo` — numa transação `immediate`: lê estado atual (ausente = `experimental`), `proximo_estado`, upsert da linha (`decidido_por`, `decidido_em`, `motivo`; linha nova leva `origem_padrao`), e grava o evento `fluxo_aprovado`/`fluxo_rebaixado` com `detalhe = json.dumps({"fluxo_id", "versao", "motivo"})` pelo `_registrar_evento(conn, ...)` estático já existente em `MenteRepository`.
  - `experimentais_da_mente(canal) -> int`.
  - `rebaixamentos(canal, limite: int) -> list[dict]` (mais recentes primeiro, com motivo).
  - `salvar_janela(canal, video_id, janela: Literal[7, 28], *, views, pct, origem: Literal["analytics","manual"], quando)` — `manual` nunca sobrescreve `analytics`.
  - `janelas(canal) -> dict[tuple[str, int], dict]`; `salvar_formato(canal, video_id, duracao_s, formato, quando)`; `formatos(canal) -> dict[str, str]`.
- Produces (repositories/mente_canal_estudos.py): `EstudosRepository.registrar_aplicacao(canal, licao_id: int, aplicacao: dict, *, conn=None) -> None` (anexa a `aplicacoes_json`; `KeyError` para lição de outro canal ou inexistente).
- Schema v13:
  - `mente_canal_fluxo_versoes(canal_id, fluxo_id, versao, estado CHECK(...3 estados), origem CHECK('embutido','criador','mente'), sessao_id REFERENCES mente_canal_sessoes(id), raciocinio, licoes_json NOT NULL DEFAULT '[]', base_fluxo_id, criada_em NOT NULL, decidido_por, decidido_em, motivo, PRIMARY KEY(canal_id, fluxo_id, versao))`
  - `mente_canal_janelas(canal_id, video_id, janela INTEGER CHECK(janela IN (7,28)), views INTEGER, percentual_assistido REAL, origem CHECK('analytics','manual'), lido_em NOT NULL, PRIMARY KEY(canal_id, video_id, janela))`
  - `mente_canal_formatos_video(canal_id, video_id, duracao_s INTEGER, formato CHECK('longo','short'), lido_em NOT NULL, PRIMARY KEY(canal_id, video_id))`

- [ ] **Step 1: Testes que falham** — em `tests/domain/test_mente_canal_experimentos.py`:
  - `test_versao_e_estavel_e_ignora_bordas`: `versao_fluxo("a")` == `versao_fluxo("  a\n")`, len 12, `versao_fluxo(None) == versao_fluxo("")`, `versao_fluxo("a") != versao_fluxo("b")`; `FluxoGeracao(...).versao == versao_fluxo(instrucoes)` e `"versao" not in fluxo.model_dump()`.
  - `test_transicoes`: tabela completa — aprovar de experimental/rebaixado → aprovado; rebaixar de experimental/aprovado → rebaixado; aprovar aprovado e rebaixar rebaixado levantam `TransicaoInvalida`.
  - `test_placar_compara_dentro_do_formato`: canal com 4 longos d7 `[100, 200, 300, 400]` e 3 shorts d7 `[1000, 2000, 3000]`; versão com longo de 400 e short de 3000 → duas entradas; longo `d7.mediana_canal == 250.0`, `razao == 1.6`; short `mediana_canal == 2000.0`, `razao == 1.5`; ambas `confianca_maxima == "baixa"` (amostra 1).
  - `test_placar_sem_base_com_menos_de_3`: 2 longos no canal → `mediana_canal is None` e `razao is None`, amostra ainda contada.
  - `test_placar_conta_amostra_por_janela`: vídeo só com d7 entra em `d7.amostra`, não em `d28.amostra`; `pct_mediana` ignora `None`.
  - `test_novo_fluxo_mente_valida`: `raciocinio` só espaços falha; 11 lições falha; `extra` falha.
- [ ] **Step 2: Rodar e ver falhar** — `uv run pytest tests/domain/test_mente_canal_experimentos.py -v` → ImportError.
- [ ] **Step 3: Implementar o domínio** (arquivos acima).
- [ ] **Step 4: Testes de repositório que falham** — em `tests/repositories/test_mente_canal_experimentos.py` (banco em `tmp_path`, `init_db`):
  - `test_migracao_v13_cria_tabelas` (schema version 13; as três tabelas existem).
  - `test_criar_fluxo_mente_grava_fluxo_versao_e_aplicacao`: depois de `criar_fluxo_mente`, `FluxosGeracaoRepository(db).obter(id, canal_id=canal)` existe, `versao(...)["estado"] == "experimental"`, `origem == "mente"`, e a lição citada tem a aplicação em `aplicacoes_json`.
  - `test_criar_fluxo_mente_e_atomico`: lição de outro canal → `KeyError` e nenhum fluxo nem versão gravados.
  - `test_decidir_registra_estado_e_evento`: aprovar versão sem linha → `aprovado`, linha com `origem_padrao`, evento `fluxo_aprovado` com `detalhe` JSON contendo `fluxo_id` e `versao`; rebaixar em seguida → `rebaixado` com motivo; aprovar duas vezes → `TransicaoInvalida` e um só evento `fluxo_aprovado`.
  - `test_janela_manual_nao_sobrescreve_analytics`: analytics 100, depois manual 50 → fica 100; manual 50 primeiro e analytics 100 depois → 100 com `origem='analytics'`.
  - `test_experimentais_da_mente_conta_so_experimental_mente`.
- [ ] **Step 5: Implementar migração e repositórios**; rodar `uv run pytest tests/domain/test_mente_canal_experimentos.py tests/repositories/test_mente_canal_experimentos.py tests/repositories -q` → PASS (as suítes de migração existentes que conferem a versão do schema devem ser atualizadas para 13).
- [ ] **Step 6: Commit** — `feat(mente-canal): versão e estado de fluxo, tabelas v13 do placar`.

### Task 2: Serviço de experimentos (versões, runs, janelas, placar, criação, decisão)

**Files:**
- Create: `src/forge/services/mente_canal_experimentos.py`
- Test: `tests/services/test_mente_canal_experimentos.py`

**Interfaces:**
- Consumes: Task 1 inteira; `FluxosGeracaoRepository`, `FLUXOS_INICIAIS`, `FLUXO_PADRAO`; `OperacaoRepository.list_runs/count_runs(canal_id=)`; `publicacao.ler_estado`; `desempenho.ler_desempenho`; `insights_canal.FUSO`, `insights_canal.atividade`; `Coleta`, `ColetorPublico.videos` (Fase 2); `EstudosRepository.registrar_cota`; `Orcamento.registrar_cota`; `RecusaRegra`; `formato_por_duracao`, `duracao_segundos`.
- Produces:
  - `versao_da_run(snapshot: dict) -> tuple[str, str]` — `(fluxo_id, versao)`; sem `fluxo_geracao` = `(FLUXO_PADRAO, versao_fluxo(None))`.
  - `class FonteJanelas(Protocol)`: `catalogo() -> list[dict]` (`video_id`, `titulo`, `publicado_em`, `run_id`); `janela(video_id: str, inicio: date, fim: date) -> dict | None` (`{"views": int|None, "percentual_assistido": float|None}`, ou `None` quando a janela não está completa); `videos(ids: list[str]) -> Coleta[list[dict]]` (os dicts da Fase 2, com `video_id` e `duracao_iso`/campo de duração que `videos_publicos` já devolve).
  - `fonte_real(ctx: ContextoCanal) -> FonteJanelas` — `catalogo()` chama `ctx.catalogo()` e lê `catalogo_canal` do canal; `janela()` usa `insights_canal.atividade(ctx.analytics, canal, inicio, fim, video_id)` e só devolve quando `completo`, mais uma consulta total de `averageViewPercentage` (status 400 = `None`, como em `insights_canal.detalhe`); `videos()` = `coletor_real(ctx.youtube).videos`.
  - `class ExperimentosMente` com `__init__(self, db, settings, canal, *, sessao_id: str | None = None, orcamento: Orcamento | None = None, agora: Callable[[], datetime] = ...)` e:
    - `versoes() -> list[dict]` — cada fluxo do canal (`FluxosGeracaoRepository.listar(canal_id=)`) na versão atual, mais versões que só existem em snapshots de runs (texto antigo de embutido): `{"fluxo_id", "versao", "nome", "descricao", "instrucoes", "estado", "origem", "raciocinio", "licoes", "base_fluxo_id", "decidido_por", "decidido_em", "motivo", "atual": bool}`. Sem linha na tabela: `estado='experimental'`, `origem='embutido'` se o id está em `FLUXOS_INICIAIS`, senão `'criador'`.
    - `runs_por_versao() -> dict[tuple[str, str], list[dict]]` — `{"run_id", "formato", "status", "video_id": str|None}`; `video_id` só quando `ler_estado(raiz/run_id)` existe, `etapa == "concluida"` e `canal_id in (canal, None)`. Snapshot ilegível = log `mente_canal_run_ilegivel` e pula.
    - `atualizar_janelas(fonte: FonteJanelas) -> dict` — `{"lidas": int, "gravadas": int, "pendentes": int, "unidades": int}`. Ordem: (1) vídeos do catálogo sem formato conhecido (nem pela run, nem em `formatos_video`) vão a `fonte.videos` em lotes de 50, cada `Coleta` registrada em `mente_canal_cota` (operação, sessão) e no `orcamento`; vídeo sem duração interpretável fica sem formato; (2) medições manuais das runs publicadas viram `origem='manual'`; (3) janelas fechadas (fim < hoje em `FUSO`) sem linha `analytics`, da publicação mais antiga, até `settings.mente_canal_max_janelas_atualizacao` leituras; `None` da fonte = continua pendente.
    - `placar() -> list[dict]` — `versoes()` com, em cada versão, `runs` (lista de `runs_por_versao`) e `placar` (entradas de `calcular_placar` daquela versão), mais `atualizado_em` (maior `lido_em` das janelas, ou `None`). Formato de vídeo: snapshot da run vence `formatos_video`; vídeo sem formato fica fora.
    - `criar_fluxo(entrada: NovoFluxoMente) -> dict` — recusas (`RecusaRegra`): `licao_desconhecida` (lição fora do canal), `fluxo_desconhecido` (`base_fluxo_id` fora de `listar`), `fluxo_duplicado` (versão igual à de um fluxo do canal), `limite_experimentos` (Decisão 7). Sucesso: `{"fluxo_id", "versao", "estado": "experimental"}`; log `mente_canal_fluxo_criado`.
    - `decidir(fluxo_id, versao, acao, *, conta, motivo) -> dict` — `KeyError` para versão ausente de `versoes()`; `ValueError` para rebaixar sem motivo; devolve a versão atualizada.

- [ ] **Step 1: Testes que falham** (fonte falsa, runs criadas pelo `OperacaoRepository`/helpers usados em `tests/api/test_mente_canal_estudos.py` ou `tests/services/test_mente_canal_estudos.py`; `publicacao.json` e `desempenho.json` escritos em `tmp_path`):
  - `test_versao_da_run_sem_fluxo_e_padrao`.
  - `test_runs_por_versao_snapshot_antigo_e_texto_mudado` (Review Focus 1): run com `fluxo_geracao` embutido de instruções diferentes das atuais aparece numa versão `atual=False` em `versoes()`; snapshot com `fluxo_geracao` malformado é pulado sem exceção.
  - `test_run_sem_publicacao_fica_fora_da_amostra` (Review Focus 5): run `completed` sem `publicacao.json` e run com `etapa="falhou"` aparecem em `runs` com `video_id None` e não entram em `placar`.
  - `test_atualizar_nao_grava_janela_aberta_ou_incompleta` (Review Focus 3): vídeo publicado há 3 dias → d7 não é lida; fonte devolve `None` para d7 fechada → `pendentes == 1`, nada gravado; segunda chamada com fonte completa grava.
  - `test_atualizar_respeita_teto_e_ordem`: 25 janelas fechadas com teto 20 → `lidas == 20`, `pendentes == 5`, as 20 mais antigas.
  - `test_atualizar_conta_cota_dos_formatos`: 60 vídeos sem formato → 2 chamadas a `fonte.videos`, 2 linhas em `mente_canal_cota`, `orcamento.cota_usada == 2` (ou o atributo que o `Orcamento` da Fase 2 expõe).
  - `test_manual_entra_sem_analytics`: `desempenho.json` com `janela=7, visualizacoes=80, percentual_assistido=41.5` → janela `manual`; leitura analytics depois sobrescreve.
  - `test_placar_short_derivado_separa_formato` (Review Focus 2): longo e Short com o mesmo fluxo → duas entradas de placar na mesma versão.
  - `test_criar_fluxo_recusas_e_sucesso`: cada um dos quatro códigos; sucesso cria experimental `origem='mente'` e aparece em `versoes()`.
  - `test_decidir_valida`: versão desconhecida → `KeyError`; rebaixar sem motivo → `ValueError`; aprovar → `estado == "aprovado"`.
- [ ] **Step 2: Rodar e ver falhar** — `uv run pytest tests/services/test_mente_canal_experimentos.py -v`.
- [ ] **Step 3: Implementar** `services/mente_canal_experimentos.py`.
- [ ] **Step 4: Rodar** — mesmo comando → PASS; `uv run pytest tests/services -q` → PASS.
- [ ] **Step 5: Commit** — `feat(mente-canal): serviço de experimentos com placar por versão e formato`.

### Task 3: Ferramentas da Mente e contexto dos ciclos

**Files:**
- Modify: `src/forge/services/mente_canal_ferramentas.py`
- Modify: `src/forge/services/mente_canal.py` (montar `ExperimentosMente`, contexto)
- Modify: `src/forge/prompts/mente_canal_sistema.md`, `src/forge/prompts/mente_canal_ciclo_semanal.md`, prompt do ciclo diário (o arquivo que `PROMPT_CICLO["ciclo_diario"]` carrega)
- Test: `tests/services/test_mente_canal_ferramentas.py` (ou o arquivo de testes de ferramentas existente), `tests/services/test_mente_canal.py` (contexto)

**Interfaces:**
- Consumes: `ExperimentosMente`, `fonte_real`, `NovoFluxoMente` (Tasks 1–2).
- Produces:
  - `LeitoresMente.janelas: Callable[[], FonteJanelas] | None = None` (em `leitores_reais`: `lambda: fonte_real(ctx())`).
  - `montar_ferramentas(..., experimentos: ExperimentosMente | None = None)`; sem `experimentos` as três ferramentas novas não existem (leitores de teste da Fase 1 seguem válidos).
  - Ferramentas:
    - `placar_experimentos` (`EntradaVazia`, sempre oferecida): `{"versoes": experimentos.placar()}` com `AVISO_DADOS` (títulos de vídeos e instruções).
    - `atualizar_placar` (`EntradaVazia`, só sem pausa e com `leitores.janelas`): `experimentos.atualizar_janelas(leitores.janelas())`.
    - `criar_fluxo` (`NovoFluxoMente`, só sem pausa; também em `conversa`): `experimentos.criar_fluxo(e)`. Descrição diz que nasce experimental, que só o criador aprova, e os quatro códigos de recusa.
    - `listar_fluxos` passa a devolver cada fluxo com `versao`, `estado` e `origem` (via `experimentos.versoes()` quando há `experimentos`, senão como hoje).
  - Contexto de `ciclo_diario`/`ciclo_semanal`/`ciclo_manual` ganha `"experimentos"`: por versão, `fluxo_id`, `versao`, `nome`, `estado`, `origem` e o placar resumido (`formato`, `d7.amostra`, `d7.razao`, `d28.razao`, `confianca_maxima`), e `"rebaixamentos_recentes"`: `ExperimentosRepository.rebaixamentos(canal, 10)` (para não repetir sugestão recusada, como manda a spec em "Memória entre ciclos").
  - Prompts: sistema diz que a Mente cria fluxos só como experimento, nunca aprova nem rebaixa, e que fluxo experimental não publica sem aprovação; diário pede `atualizar_placar` antes de olhar o placar; semanal revisa o placar, cria no máximo um fluxo por semana e só apoiado em lição registrada (cita os ids), recomenda promoção ou rebaixamento no relatório com amostra e razão, e não repete fluxo rebaixado.

- [ ] **Step 1: Testes que falham:**
  - `test_ferramentas_de_experimento_por_estado`: sem pausa → `placar_experimentos`, `atualizar_placar`, `criar_fluxo` presentes; pausada → só `placar_experimentos`; `conversa` sem pausa → `criar_fluxo` presente; sem `experimentos` → nenhuma das três.
  - `test_criar_fluxo_recusa_vira_passo_recusado`: modelo falso chama `criar_fluxo` com lição inexistente → passo gravado com a recusa `licao_desconhecida` e o loop continua.
  - `test_listar_fluxos_traz_estado_e_versao`.
  - `test_contexto_do_ciclo_traz_experimentos_e_rebaixamentos`: depois de rebaixar uma versão com motivo, a `HumanMessage` do ciclo contém o motivo e o `fluxo_id`.
  - `test_nenhuma_ferramenta_muda_estado_de_fluxo`: o conjunto de nomes de `montar_ferramentas` (sem pausa, ciclo) não contém nada que case `aprovar|rebaixar|promover|editar_fluxo`.
- [ ] **Step 2: Rodar e ver falhar.**
- [ ] **Step 3: Implementar.**
- [ ] **Step 4: Rodar** `uv run pytest tests/services -q -k mente` e `uv run pytest tests/api -q -k mente` → PASS.
- [ ] **Step 5: Commit** — `feat(mente-canal): criar_fluxo, placar e atualizar_placar no laço da Mente`.

### Task 4: Rotas da API

**Files:**
- Create: `src/forge/api/routes/mente_canal_experimentos.py`
- Modify: o registro de routers (onde `mente_canal_estudos` é incluído)
- Test: `tests/api/test_mente_canal_experimentos.py`

**Interfaces:**
- Consumes: `ExperimentosMente`, `fonte_real`, `ContextoCanal` (via a mesma dependência que `mente_canal_estudos.py` usa), `TransicaoInvalida`.
- Produces (prefixo `/api/canais/{canal}/mente`, todas sob `exigir_canal`):
  - `GET /experimentos` → `{"versoes": placar(), "atualizado_em": ...}`; nunca chama YouTube.
  - `POST /experimentos/atualizar` → `atualizar_janelas(fonte_real(ctx))` com a credencial de quem pede; sem escopos de leitura + analytics → 409 `reconectar` (mesma checagem de `conexao` dos leitores); `YouTubeAuthError`/`YouTubeSessaoExpirada` → 409 `reconectar`; `YouTubeQuotaError` → 429 `cota_youtube`.
  - `POST /experimentos/{fluxo_id}/{versao}/aprovar` body `{"motivo": str | null}` e `POST .../rebaixar` body `{"motivo": str}` (1–500, aparado) → versão atualizada; versão desconhecida → 404; transição inválida → 409 `transicao_invalida`; o evento registra a conta da sessão.
  - `fluxo_id` validado por `FluxoId`, `versao` por `^[0-9a-f]{12}$` (422 fora disso).

- [ ] **Step 1: Testes que falham** (cliente de teste e fixtures de canal de `tests/api/test_mente_canal_estudos.py`):
  - `test_get_experimentos_lista_embutidos_como_experimental` (os três embutidos, `origem='embutido'`).
  - `test_aprovar_e_rebaixar_registram_evento_com_conta`; `GET /eventos` mostra `fluxo_aprovado` e `fluxo_rebaixado`.
  - `test_rebaixar_sem_motivo_422`; `test_transicao_invalida_409`; `test_versao_desconhecida_404`; `test_versao_malformada_422`.
  - `test_atualizar_sem_credencial_409_reconectar`; `test_atualizar_com_fonte_falsa` (fonte injetada por `monkeypatch` em `fonte_real`).
  - `test_escrita_exige_origem_do_studio` (POST sem `Origin` do Studio → recusado pelo middleware, como nas rotas da Fase 2).
- [ ] **Step 2: Rodar e ver falhar.**
- [ ] **Step 3: Implementar e registrar o router.**
- [ ] **Step 4: Rodar** `uv run pytest tests/api -q -k mente` → PASS.
- [ ] **Step 5: Commit** — `feat(api): rotas de experimentos da Mente`.

### Task 5: Aba Experimentos no painel

**Files:**
- Create: `web/lib/mente-experimentos.ts`, `web/components/mente-experimentos.tsx`, `web/components/mente-experimentos.test.tsx`
- Modify: `web/components/mente.tsx` (`AbaMente` ganha `"experimentos"`, entre Visão geral e Estudos, na ordem da spec), `web/components/mente-estudos.tsx` (lição mostra "Aplicada em" a partir de `aplicacoes`), `web/app/globals.css` (classes `mente-exp-*` no padrão das `mente-estudos-*`)

**Interfaces:**
- Consumes: rotas da Task 4; `api` helpers que `web/lib/mente-estudos.ts` usa.
- Produces: `MenteExperimentos({ canal }: { canal: string })`.
  - Lista por fluxo: nome, versão (12 hex, fonte mono), selo de estado (Experimental / Aprovado / Rebaixado), origem (Embutido / Criador / Mente), versões antigas marcadas "versão anterior".
  - Origem Mente mostra raciocínio, lições citadas (ids) e fluxo base.
  - Placar por formato: amostra, razão D+7 e D+28 ("1,6× a mediana", vírgula decimal), % assistido mediano, confiança máxima; sem base mostra "sem base de comparação (menos de 3 vídeos no formato)". Lista de runs com link para a run (`/runs/<id>` no padrão do painel) e vídeo (`https://youtu.be/<id>`).
  - Botões: Aprovar (de experimental/rebaixado), Rebaixar (de experimental/aprovado, abre campo de motivo obrigatório). Erro 409 mostra a mensagem.
  - "Atualizar números" chama `POST /experimentos/atualizar`, mostra `gravadas` e `pendentes`, e "Atualizado em".
  - Estado vazio impossível (há sempre os embutidos); carregamento e erro no padrão das outras abas.

- [ ] **Step 1: Testes Vitest que falham:** renderiza versões com estado e origem; Rebaixar sem motivo não envia; Aprovar envia POST e re-renderiza com "Aprovado"; razão formatada `1,6×`; sem base mostra o texto; Atualizar mostra pendentes; aba aparece em `mente.tsx` na ordem Visão geral, Experimentos, Estudos, Log.
- [ ] **Step 2: Rodar e ver falhar** — `cd web && npx vitest run components/mente-experimentos.test.tsx`.
- [ ] **Step 3: Implementar.**
- [ ] **Step 4: Rodar** `cd web && npx vitest run && npx tsc --noEmit && npm run lint` → PASS.
- [ ] **Step 5: Commit** — `feat(studio): aba Experimentos da Mente`.

### Task 6: Documentação

**Files:**
- Modify: `CLAUDE.md` (seção "Mente do canal, Fase 3: Experimentos" depois da Fase 2; atualizar a frase da Fase 1 que diz que Experimentos não existe), `docs/superpowers/specs/2026-11-26-mente-do-canal-design.md` (Fase 3 marcada entregue com link para este plano, como a Fase 2)

- [ ] **Step 1:** Escrever a seção no estilo das Fases 1–2: versão por hash e por que `@property`; tabelas v13; transições e quem decide; placar (formato, mínimo 3, janelas fechadas e completas, manual vs analytics, teto por atualização); ferramentas e o que a pausa tira; rotas; aba; as decisões 4–7 deste plano como "fica para a Fase 4".
- [ ] **Step 2:** `uv run pytest tests/test_documentation.py -q` → PASS.
- [ ] **Step 3: Commit** — `docs(mente-canal): fase 3 de experimentos`.
