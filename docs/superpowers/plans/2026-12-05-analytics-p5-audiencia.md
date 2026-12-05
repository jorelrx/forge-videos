# Projeto 5: audiência por fluxo e Vídeos e insights — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cada fluxo passa a declarar e mostrar a métrica que tenta mover (comentários, abertura, % assistido...), o placar e a tela Fluxos comparam essas métricas contra o canal, e Vídeos e insights (canal e vídeo) é redesenhado sobre o histórico por vídeo do Projeto 4, sem consultar o YouTube na requisição.

**Architecture:** Backend primeiro: métrica-alvo (v20), placar com as métricas novas, análise de público ampliada, coleta que completa formatos, leitura do histórico do vídeo e catálogo com ordens e filtros novos — tudo lido do banco. Depois a ferramenta da Mente e as três telas sobre a base de gráficos do Projeto 1.

**Tech Stack:** Python 3.12, FastAPI, SQLite, pydantic, structlog, pytest; Next.js 16 / React 19 / TypeScript, vitest + jsdom.

**Spec:** [docs/superpowers/specs/2026-12-04-analytics-insights-design.md](../specs/2026-12-04-analytics-insights-design.md), seções "Projeto 5", "Fontes de dados", "Mudanças do YouTube…", "O que tornaria isto um fracasso", "Testes e aceite"; telas-modelo `tela-video.html` e `tela-fluxos.html`. Plano anterior: [P4](2026-12-05-analytics-p4-metricas.md) (tabelas `metricas_video_dia`, `retencao_video`, `trafego_video`, `videos_coleta`; janelas com dez métricas).

## Global Constraints

- **Nada síncrono com o YouTube numa rota de leitura.** As rotas novas (`/videos/{id}/historico`, catálogo ampliado, análise de fluxos) só leem o banco e as pastas das execuções; a coleta continua em fundo pelo `leitura()`.
- **Um número só para a mesma coisa.** Views, % assistido e as demais métricas de D+7 e D+28 vêm sempre de `mente_canal_janelas`, no placar, na tela Fluxos, no catálogo e na página do vídeo. A soma dos dias (`metricas_video_dia`) só aparece quando a janela ainda não foi lida, e então a tela diz "soma dos dias".
- **Longo e Short nunca na mesma escala**; "Retenção por fluxo" só no longo.
- **Mediana só com 3 ou mais valores**; mediana do canal só com `AMOSTRA_MINIMA_CANAL` (3) ou mais; confiança limitada pela amostra de D+7 (`limitar_confianca`). Nenhum gráfico aponta vencedor com amostra abaixo de 3.
- **Taxas por mil views** (`taxa_por_mil`, piso 100 views na mesma janela); abaixo disso, nulas, nunca zero.
- **Retenção na abertura:** 30 s no longo, 3 s no Short (`ABERTURA_SEGUNDOS`); pode passar de 1 no Short.
- **`views` é o padrão**, `views engajadas` ao lado; gráfico de série que atravessa 16/11/2026 marca essa data.
- **Todo gráfico** com tabela gêmea, fonte e data de leitura, e o `n` de todo agregado (regras do Projeto 1 em CLAUDE.md, "Gráficos do painel").
- **Origens de tráfego** com os nomes em português de `rotulo_origem` (`ROTULO_ORIGEM`).
- **Migração linear:** `LATEST_SCHEMA_VERSION` 19 → 20.
- **A Mente lê pouco:** saída compacta, `AVISO_DADOS` quando há texto de terceiros, JSON nunca cortado no meio.
- **Painel Next 16:** antes de escrever código em `web/`, ler o guia em `web/node_modules/next/dist/docs/` (`web/AGENTS.md`).
- **Convenções:** nomes de domínio em português, `structlog` chave=valor, nenhum f-string em log; testes sem rede e sem o banco de produção.

## Decisões deste plano

1. **Métricas de público** (ordem fixa, usada em todo seletor): `views_d7`, `percentual_assistido`, `retencao_abertura`, `comentarios_mil`, `curtidas_mil`, `inscritos_mil`. As cinco primeiras menos `curtidas_mil` são as métricas-alvo possíveis (`MetricaAlvo`, como na spec). `percentual_assistido`, as taxas por mil e as views são da janela D+7; a abertura é uma por vídeo.
2. **Alvo dos embutidos em código:** `ALVO_EMBUTIDO = {"comentarios": "comentarios_mil", "gancho-inicial": "retencao_abertura"}`; `padrao` sem alvo. Alvo efetivo = o gravado em `mente_canal_fluxo_versoes.metrica_alvo`, senão o do código. Gravar `null` volta ao do código. `metrica_alvo` **não** entra em `FluxoGeracao` (os snapshots validam com `extra="forbid"`).
3. **Definir alvo** é ação do criador registrada em `mente_canal_eventos` (`fluxo_alvo_definido`); não vira marco da linha do tempo (o conjunto `TIPOS` fica como está).
4. **Bloco de público por janela** ganha `metricas` (`percentual_assistido`, `comentarios_mil`, `curtidas_mil`, `inscritos_mil`, cada um `{amostra, mediana, mediana_canal, razao}`); as chaves de hoje (`amostra`, `mediana`, `mediana_canal`, `razao`, `pct_mediana`, das views) ficam como estão, para a aba Experimentos não quebrar. A abertura entra uma vez por entrada do placar (`abertura`, mesmo formato), fora das janelas. "Inscritos" é `inscritos_ganhos` (é o que a spec chama de inscritos por mil).
5. **Seletor da tela Fluxos** começa na métrica-alvo efetiva do fluxo escolhido (o mesmo "fluxo escolhido" do painel de notas: padrão o de mais vídeos); sem alvo, `views_d7`. O detalhe do fluxo tem o controle "Métrica-alvo" (grava pela rota nova) e o bloco de público dele na métrica-alvo.
6. **Página do vídeo** lê uma rota nova só do banco, `GET /api/canais/{canal}/videos/{id}/historico?periodo=d7|d28|tudo` (padrão `d7`). A rota antiga `GET /videos/{id}` continua servindo cabeçalho, pauta de origem, medição manual e o agendamento da coleta. A tabela de retenção escondida em `<details>` sai; a curva vem de `retencao_video`.
7. **Período do vídeo:** `d7` = dia de publicação (fuso `America/Los_Angeles`) até +6; `d28` até +27; `tudo` da publicação até `dias_lidos_ate`. `fechado` usa o mesmo predicado das janelas (`fim < hoje − ATRASO_ANALYTICS_DIAS`). Totais de `d7`/`d28`, **campo a campo**: o valor da janela quando não é nulo; senão o dos dias (contagens somadas; médias pela regra da Tarefa 5). `origem` diz `janela`, `dias` ou `misto`, e a tela escreve "soma dos dias" quando algum campo veio dos dias. Isso cobre as janelas antigas, que ainda não foram relidas com as colunas novas. A razão contra a mediana do formato só existe em `d7`/`d28`.
11. **Uma fonte para D+7, D+28 e as medianas do canal.** O conjunto de vídeos do canal com formato, os valores de janela de cada vídeo e as medianas do canal no formato saem de `ExperimentosMente.base_publico()` (`VideoJanelas`), a mesma origem do placar e da tela Fluxos, com a mesma regra de origem (linha `analytics` ou `manual`, como já é lida hoje). A Tarefa 5 lê dali; a Tarefa 6 faz o mesmo `JOIN` (qualquer origem, formato com o snapshot vencendo) e um teste cruzado confere os quatro lugares.
8. **Catálogo** ganha `formato`, `fluxo_id`, `fluxo_nome`, `views_d7`, `percentual_assistido` (D+7), `retencao_abertura`; ordens novas `views_d7`, `percentual_assistido`, `retencao_abertura`, `comentarios` (`comentarios_total`, o vitalício que o YouTube mostra); filtros `formato` e `fluxo`, que entram na assinatura do cursor; valor ausente ordena depois de qualquer valor (sentinela `-1`).
9. **Indicadores do canal:** o período anterior passa a pedir as mesmas métricas do atual (`CANAL`), então a variação de inscritos líquidos (`inscritos_ganhos − inscritos_perdidos`) e de comentários sai da consulta de canal, como views e minutos. Relatório antigo em cache sem essas chaves mostra "—".
10. **Pendências do P4 que entram:** a coleta das telas completa formato e duração antes de coletar (1 unidade da Data API por 50 vídeos); entre os já coletados, os vídeos com menos de 35 dias têm prioridade **em até metade do teto** (`teto // 2`), e o resto do teto segue a rotação do P4 por `coletado_em`, para os vídeos velhos nunca ficarem sem vez. **Do P1:** `TabelaDados` com ordem controlada e linha clicável com papel acessível; última marca do eixo X não encosta na vizinha; colunas e minigráfico com valor negativo (inscritos líquidos e curtidas por dia podem ser negativos).

## Review Focus

1. Vídeo sem execução, sem formato, sem duração ou sem curva: catálogo e página mostram "—", sem abertura, sem faixas de seção, sem erro (Tarefas 5, 6, 10, 11).
2. Short: abertura em 3 s, nenhuma curva no gráfico "Retenção por fluxo", sem faixas de seção (Tarefas 3, 5, 9, 11).
3. Fluxo com 1 ou 2 vídeos: nenhuma mediana desenhada, curvas individuais finas, confiança baixa (Tarefas 2, 3, 9).
4. Cursor do catálogo com as ordens novas e valores nulos; trocar filtro volta à primeira página; cursor de outro filtro é recusado (Tarefas 6, 10).
5. Vídeo com menos de 10 dias: janela D+7 ainda não lida, totais pela soma dos dias com o aviso, sem razão (Tarefas 5, 11).

---

### Task 1: Métrica-alvo (v20, domínio, repositório, rota, ferramenta)

**Files:**
- Modify: `src/forge/repositories/migrations.py` (`_upgrade_v19_to_v20`, `LATEST_SCHEMA_VERSION = 20`), `src/forge/domain/mente_canal_experimentos.py`, `src/forge/domain/mente_canal.py` (`AcaoEvento`), `src/forge/repositories/mente_canal_experimentos.py`, `src/forge/services/mente_canal_experimentos.py` (`_montar_versoes`, `definir_alvo`, `criar_fluxo`), `src/forge/api/routes/mente_canal_experimentos.py`, `src/forge/services/mente_canal_ferramentas.py` (descrição de `criar_fluxo`)
- Test: `tests/repositories/test_migrations.py`, `tests/repositories/test_metricas_video.py` (a asserção `== 19` passa a `== 20`), `tests/domain/test_mente_canal_experimentos.py`, `tests/repositories/test_mente_canal_experimentos.py`, `tests/api/test_mente_canal_experimentos.py`, `tests/services/test_mente_canal_ferramentas.py`

**Interfaces:**
- Produces (domínio): `MetricaAlvo = Literal["views_d7","percentual_assistido","retencao_abertura","comentarios_mil","inscritos_mil"]`; `METRICAS_PUBLICO: tuple[str, ...] = ("views_d7","percentual_assistido","retencao_abertura","comentarios_mil","curtidas_mil","inscritos_mil")`; `ALVO_EMBUTIDO: dict[str, MetricaAlvo]`; `alvo_efetivo(fluxo_id: str, gravado: str | None) -> str | None`. `NovoFluxoMente` ganha `metrica_alvo: MetricaAlvo | None = None`.
- Produces (repositório): `ExperimentosRepository.definir_alvo(canal, fluxo_id, versao, alvo: str | None, *, conta, origem_padrao, quando) -> None` (transação `immediate`; cria a linha `experimental` com `origem_padrao` quando falta, como `decidir`; grava o evento `fluxo_alvo_definido` com `{"fluxo_id","versao","metrica_alvo"}`); `criar_fluxo_mente(..., metrica_alvo=None)`.
- Produces (serviço): cada versão de `ExperimentosMente.versoes()`/`placar()` traz `metrica_alvo` (gravado) e `metrica_alvo_efetiva`; `ExperimentosMente.definir_alvo(fluxo_id, versao, alvo, *, conta) -> dict` (`KeyError` para versão desconhecida, como `decidir`).
- Produces (rota): `PUT /api/canais/{canal}/mente/experimentos/{fluxo_id}/{versao}/alvo`, corpo `{"metrica_alvo": MetricaAlvo | null}`, devolve `{fluxo_id, versao, metrica_alvo, metrica_alvo_efetiva}`; 404 `versao_nao_encontrada`; valor fora do conjunto é 422 de validação.

- [ ] **Step 1: Testes que falham**
  - `test_migracao_v20_acrescenta_metrica_alvo`: coluna existe; `INSERT` com `metrica_alvo='outra'` levanta `sqlite3.IntegrityError`; `NULL` aceito.
  - `test_alvo_efetivo`: `alvo_efetivo("comentarios", None) == "comentarios_mil"`; `alvo_efetivo("gancho-inicial", None) == "retencao_abertura"`; `alvo_efetivo("padrao", None) is None`; `alvo_efetivo("comentarios", "views_d7") == "views_d7"`; `alvo_efetivo("personalizado-x", None) is None`.
  - `test_definir_alvo_cria_linha_e_evento`: versão sem linha → linha `experimental` com o alvo; um evento `fluxo_alvo_definido` com o detalhe; definir `None` depois deixa `metrica_alvo` nulo e o efetivo volta ao do código.
  - `test_put_alvo` (API): 200 com o corpo acima; versão desconhecida 404 `versao_nao_encontrada`; `"metrica_alvo": "outra"` 422; `GET /experimentos` traz `metrica_alvo_efetiva == "comentarios_mil"` para o embutido Comentários sem linha.
  - `test_criar_fluxo_grava_alvo`: `criar_fluxo` com `metrica_alvo="inscritos_mil"` grava na linha; sem o campo, nulo.
- [ ] **Step 2:** `uv run pytest tests/repositories tests/domain/test_mente_canal_experimentos.py tests/api/test_mente_canal_experimentos.py -q` falha.
- [ ] **Step 3:** Implementar. Migração: `ALTER TABLE mente_canal_fluxo_versoes ADD COLUMN metrica_alvo TEXT CHECK(metrica_alvo IS NULL OR metrica_alvo IN (...))`. `AcaoEvento` ganha `fluxo_alvo_definido`. A descrição de `criar_fluxo` menciona o parâmetro opcional e o conjunto fechado (ajustar `test_nomes_e_descricoes` se ele fixar o texto).
- [ ] **Step 4:** Passa; `uv run pytest -q` sem falha nova.
- [ ] **Step 5: Commit** `feat: metrica-alvo por versao de fluxo (v20)`

---

### Task 2: Placar com as métricas novas

**Files:**
- Modify: `src/forge/domain/mente_canal_experimentos.py` (`VideoJanelas`, `_bloco`, `calcular_placar`), `src/forge/services/mente_canal_experimentos.py` (`_base_publico`, `compactar_versao`), `src/forge/services/analise_fluxos.py` (`_BLOCO_VAZIO`, `analise_compacta`), `web/lib/mente-experimentos.ts` (tipo `BlocoPlacar` com os campos novos opcionais; nada muda na aba Experimentos)
- Test: `tests/domain/test_mente_canal_experimentos.py`, `tests/services/test_mente_canal_experimentos.py`, `tests/services/test_mente_canal_ferramentas.py`

**Interfaces:**
- Consumes: Task 1 (`METRICAS_PUBLICO`); `taxa_por_mil`, `PISO_VIEWS_TAXA` (P4).
- Produces: `VideoJanelas` ganha `d7_comentarios`, `d7_curtidas`, `d7_inscritos`, `d28_comentarios`, `d28_curtidas`, `d28_inscritos` (`int | None`) e `abertura: float | None`. Bloco de janela = chaves de hoje + `metricas: {percentual_assistido, comentarios_mil, curtidas_mil, inscritos_mil}`, cada uma `{amostra, mediana, mediana_canal, razao}` (mesmas regras das views: mediana do canal no mesmo formato só com 3 ou mais; razão `round(mediana/mediana_canal, 2)` só com as duas e `mediana_canal` não zero). Entrada do placar ganha `abertura` no mesmo formato. `compactar_versao` leva `metricas` e `abertura` (sem listas de vídeos). `_BLOCO_VAZIO` com os campos novos vazios (`amostra` 0).

- [ ] **Step 1: Testes que falham**
  - `test_placar_taxas_por_mil_com_piso`: vídeo com 1.000 views e 3 comentários na D+7 dá `comentarios_mil` 3,0; vídeo com 99 views fica fora da amostra da taxa (não conta zero).
  - `test_placar_metricas_mediana_canal_so_com_3`: com 2 vídeos do canal no formato, `mediana_canal` e `razao` nulas em toda métrica.
  - `test_placar_abertura_por_versao`: abertura entra uma vez por entrada, com amostra dos vídeos que a têm; Short e longo em entradas separadas.
  - `test_placar_chaves_antigas_intactas`: `d7` mantém `amostra, mediana, mediana_canal, razao, pct_mediana` com os mesmos valores de antes para o mesmo dado.
  - `test_base_publico_le_extras_e_abertura` (serviço): janela gravada com `comentarios` e `videos_coleta.retencao_abertura` chegam ao `VideoJanelas`; janela `manual` (extras nulos) não inventa taxa.
  - `test_placar_compacto_leva_metricas` (ferramenta): `placar_experimentos` devolve `metricas` e `abertura` e continua abaixo de `LIMITE_SAIDA` com 3 fluxos.
- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Passa; `uv run pytest -q` sem falha nova; `cd web; npx tsc --noEmit` sem erro novo.
- [ ] **Step 5: Commit** `feat: placar com taxas por mil, percentual e abertura`

---

### Task 3: Análise por fluxo, público ampliado

**Files:**
- Modify: `src/forge/services/analise_fluxos.py` (`analise_do_canal`, `_publico`, `analise_compacta`), `src/forge/repositories/metricas_video.py` (leitura das curvas de vários vídeos de uma vez)
- Test: `tests/api/test_fluxos.py`, `tests/services/test_mente_canal_ferramentas.py`

**Interfaces:**
- Consumes: Tasks 1 e 2.
- Produces (resposta de `GET /fluxos/analise`, chaves que só se somam):
  - cada fluxo: `metrica_alvo`, `metrica_alvo_efetiva`; `publico.abertura`; cada ponto de `publico.pontos` ganha `valores: {<métrica de METRICAS_PUBLICO>: number | null}` (mantém `views_d7`) e entra quando ao menos um valor não é nulo.
  - `canal.metricas: {<métrica>: {mediana, n}}` (mediana do canal no formato, sem os filtros de período e autor, só com 3 ou mais), além de `mediana_d7`/`n_d7`.
  - `retencao`: `null` no Short; no longo `{"canal": {"n", "mediana": list[float] | null}, "fluxos": {"<fluxo_id>:<versao>": {"n", "mediana": list[float] | null, "videos": [{"video_id", "pontos": list[float | null]}]}}}`. Cada lista tem 100 posições (pontos 1 a 100 de `retencao_video`); a mediana é por ponto, sobre os vídeos que o têm, só com 3 ou mais vídeos; `videos` só vem quando `n < 3`. Os vídeos do fluxo seguem os filtros da tela; os do canal não.
  - `MetricasVideoRepository.curvas(canal, video_ids: list[str]) -> dict[str, list[float | None]]`.
- `analise_compacta` leva `metrica_alvo_efetiva` e, do público, `abertura` e o `d7` com `metricas` (sem pontos nem curvas).

- [ ] **Step 1: Testes que falham** (cenários do `tests/api/test_fluxos.py`, com `_janela` e `retencao_video` inseridos direto)
  - `test_publico_pontos_tem_todas_as_metricas`: ponto com `valores` das seis; vídeo só com abertura (sem D+7) aparece com `views_d7` nulo.
  - `test_canal_metricas_mediana_so_com_3`.
  - `test_retencao_por_fluxo_longo`: 3 vídeos do fluxo com curva → `mediana` de 100 posições e sem `videos`; fluxo com 2 vídeos → `mediana` nula e `videos` com 2 curvas; `formato=short` → `retencao` nulo.
  - `test_fluxo_traz_alvo_efetivo`.
  - `test_nao_chama_o_youtube` continua passando (a análise não monta cliente).
- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Passa; `test_sem_filtros_o_publico_bate_com_experimentos` continua passando.
- [ ] **Step 5: Commit** `feat: publico por metrica e retencao por fluxo na analise`

---

### Task 4: Coleta completa formatos e prioriza vídeos novos

**Files:**
- Modify: `src/forge/services/mente_canal_experimentos.py` (`completar_formatos`, público), `src/forge/services/catalogo_canal.py` (`ContextoCanal.metricas`), `src/forge/services/coleta_metricas.py` (chave de ordem)
- Test: `tests/services/test_coleta_metricas.py`, `tests/services/test_mente_canal_experimentos.py`, `tests/api/test_insights.py`

**Interfaces:**
- Produces: `ExperimentosMente.completar_formatos(fonte: FonteJanelas, *, prazo_s: float | None = None) -> int` (unidades gastas; mesmo caminho de `_completar_formatos`, com a cota contada em `mente_canal_cota`). `ContextoCanal.metricas` agenda uma função que roda `completar_formatos(fonte_janelas)` e depois `coletar(...)`; erro não fatal dos formatos vira o log `metricas_formatos_falhou` e a coleta segue; erro fatal (`_FATAIS`) propaga ao `leitura()` como hoje.
- **Ponto único de substituição nos testes:** os testes que montam um `ContextoCanal` real e hoje só substituem `coletar` (fixture autouse de `tests/api/test_mente_canal_experimentos.py`, fixture `coletas` de `tests/api/test_insights.py`) passam a substituir também `ExperimentosMente.completar_formatos`; conferir com uma fonte que levanta em qualquer chamada que nenhum teste chega à Data API.
- Ordem de `coletar`: nunca coletados primeiro (como hoje); depois, até `teto // 2` vídeos jovens (publicados há menos de 35 dias, `IDADE_MAXIMA_DIAS`) pela ordem de `coletado_em`; o resto do teto pela rotação do P4 (`coletado_em`, execução antes, mais novo antes) sobre os que sobraram, jovens ou não.

- [ ] **Step 1: Testes que falham**
  - `test_coleta_das_telas_completa_formatos_antes` (API, com a fonte falsa de `test_insights.py`): vídeo sem linha em `mente_canal_formatos_video` ganha a linha e a abertura na mesma coleta.
  - `test_falha_nos_formatos_nao_impede_a_coleta`.
  - `test_jovem_vem_antes_dos_velhos_ja_coletados`: teto 2, dois vídeos velhos coletados há 3 dias e um jovem coletado ontem → o jovem é lido, mais o velho de coleta mais antiga.
  - `test_jovens_nao_tomam_o_teto_inteiro`: teto 30, 40 jovens e 10 velhos todos já coletados → ao menos 15 dos lidos saem da rotação, e em coletas seguidas todo velho é lido.
  - Os testes de ordem do P4 (`test_teto_e_ordem`, `test_segunda_coleta_cobre_os_que_ficaram_de_fora`, `test_terceira_coleta_comeca_pelos_de_coleta_mais_antiga`) continuam passando; se um deles mudar por causa da regra nova, ajustar o cenário (não a regra) e dizer no relatório.
- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Passa; `uv run pytest -q` sem falha nova.
- [ ] **Step 5: Commit** `feat: coleta completa formatos e prioriza videos novos`

---

### Task 5: Histórico do vídeo (serviço e rota, só banco)

**Files:**
- Create: `src/forge/services/historico_video.py`
- Modify: `src/forge/api/routes/insights.py` (rota nova)
- Test: `tests/services/test_historico_video.py`, `tests/api/test_insights.py`

**Interfaces:**
- Consumes: `MetricasVideoRepository.dias/retencao/trafego/coleta`, `ExperimentosRepository.janelas`, `mente_canal_formatos_video` e snapshot da execução (formato vence como no placar), `catalogo_canal`, `Embalagem` (`video/embalagem.json` da execução), `rotulo_origem`, `linhas_diarias`, `ABERTURA_SEGUNDOS`, `insights_canal.FUSO`.
- Produces: `historico_video(db, settings, canal: str, video_id: str, periodo: Literal["d7","d28","tudo"], *, hoje: date) -> dict | None` (`None` = fora do catálogo) e `GET /api/canais/{canal}/videos/{video_id}/historico?periodo=` (mesma guarda de acesso de `GET /videos/{video_id}`; 404 fora do catálogo; não monta cliente do YouTube). Forma:

```
{video_id, formato|null, duracao_s|null, publicado_em, periodo, inicio, fim, fechado: bool,
 totais: {views, views_engajadas, minutos, duracao_media_s, percentual_assistido, comentarios,
          curtidas, compartilhamentos, inscritos_ganhos, inscritos_perdidos, origem: "janela"|"dias"},
 mediana_formato: {valor|null, n}, razao|null,
 dias: [linhas de linhas_diarias entre inicio e min(fim, dias_lidos_ate)],
 retencao: null | {pontos: [{ponto, proporcao, relativa}], abertura|null, abertura_segundos, lida_em},
 trafego: [{origem, rotulo, views, minutos}], trafego_periodo: {inicio, fim}|null,
 secoes: [{secao, titulo, inicio_s, fim_s}],
 coleta: {coletado_em|null, dias_lidos_ate|null}}
```

  Regras: `inicio`/`fim` e `fechado` pela Decisão 7. Valores de janela e `mediana_formato` vêm de `ExperimentosMente.base_publico()` (Decisão 11), nunca de uma leitura própria de `mente_canal_janelas`. `totais` campo a campo (Decisão 7): janela quando não nula, senão dias (contagens somadas, `duracao_media_s = minutos*60/views` com views > 0, `percentual_assistido` média dos dias ponderada pelas views); `origem` `janela`/`dias`/`misto`. `mediana_formato` e `razao` só em `d7`/`d28` (mediana das views da janela do canal no mesmo formato, com 3 ou mais). `secoes` só com execução, `capitulos_estimados` falso e duração conhecida: cada capítulo vai de `inicio_segundos` ao início do seguinte (o último até a duração); embalagem ausente ou ilegível dá lista vazia, nunca erro.

- [ ] **Step 1: Testes que falham** (`tests/services/test_historico_video.py`, banco em `tmp_path`)
  - `test_d7_usa_a_janela_quando_existe`: janela com 43 views e dias somando 43 → `totais.views == 43`, `origem == "janela"`.
  - `test_d7_sem_janela_soma_os_dias`: `origem == "dias"`, `razao` nula quando a janela não existe.
  - `test_janela_antiga_completa_pelos_dias`: janela com views e % mas comentários e minutos nulos → views da janela, comentários e minutos dos dias, `origem == "misto"`.
  - `test_fechado_usa_o_predicado_das_janelas`: com `fim == hoje − 3`, `fechado` é falso.
  - `test_razao_contra_mediana_do_formato`: 3 longos com D+7 16, 10, 20 e o vídeo com 43 → `mediana_formato.valor == 16`, `razao == 2.69`.
  - `test_short_abertura_em_3_segundos_e_sem_secoes`.
  - `test_secoes_so_com_tempos_reais`: `capitulos_estimados=True` → `secoes == []`; falso → faixas com `fim_s` do capítulo seguinte e o último até a duração.
  - `test_trafego_com_rotulo_portugues`.
  - `test_video_sem_formato_nem_curva`: `formato` nulo, `retencao` nula, sem erro.
  - `test_tudo_vai_ate_dias_lidos_ate`.
  - API: `test_historico_nao_chama_o_youtube` (fonte que levanta em qualquer chamada) e `test_historico_fora_do_catalogo_404`.
- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Passa.
- [ ] **Step 5: Commit** `feat: historico do video lido do banco`

---

### Task 6: Catálogo com ordens e filtros novos; indicadores do canal

**Files:**
- Modify: `src/forge/repositories/catalogo_canal.py` (`pagina`), `src/forge/api/routes/insights.py` (`GET /videos`), `src/forge/services/insights_canal.py` (`resumo`)
- Test: `tests/api/test_insights.py`, `tests/services/test_insights_canal.py`

**Interfaces:**
- Produces (`pagina`): parâmetros novos `formato: Literal["longo","short"] | None`, `fluxo: str | None`; `ordem` aceita também `views_d7`, `percentual_assistido`, `retencao_abertura`, `comentarios`. Cada linha ganha `formato`, `fluxo_id`, `fluxo_nome`, `views_d7`, `percentual_assistido`, `retencao_abertura`. Formato: execução → `formato` do snapshot (ausente = `longo`); sem execução → `mente_canal_formatos_video`. Fluxo: só vídeo com execução; snapshot sem `fluxo_geracao` = `padrao`; nome do snapshot, ou o de `FLUXOS_INICIAIS` para os embutidos. Chaves de ordem decrescentes com sentinela (`-COALESCE(valor, -1)`), desempate por `video_id`. `views_d7` e `percentual_assistido` vêm da janela 7 com a mesma regra de origem do placar (Decisão 11). A assinatura do cursor inclui `formato` e `fluxo`; quando a ordem depende das janelas ou da coleta, a versão do cursor inclui o maior `lido_em` das janelas e o `sucesso` da linha `metricas` de `leituras_canal` (o carimbo da coleta inteira, não o `coletado_em` de cada vídeo, que muda durante os 120 s de uma coleta e faria "Próxima página" dar 409 a cada clique).
- Produces (`GET /videos`): query `formato`, `fluxo`, `ordem` ampliada; resposta ganha `fluxos: [{id, nome}]` (fluxos presentes no catálogo do canal, para o filtro).
- Produces (`resumo`): o período anterior usa `metricas=CANAL`; `comparacao` ganha `inscritos_liquidos` e `comentarios`; o atual ganha `inscritos_liquidos` (`inscritos_ganhos − inscritos_perdidos`, nulo se faltar uma das duas).

- [ ] **Step 1: Testes que falham**
  - `test_ordem_views_d7_com_nulos_no_fim` e o mesmo para `retencao_abertura`.
  - `test_filtro_formato_e_fluxo`: Short de execução, longo externo com formato na tabela, vídeo sem formato (fica fora de qualquer filtro de formato e aparece sem filtro).
  - `test_cursor_de_outro_filtro_e_recusado` (409 `cursor_desatualizado` ou 422, conforme o caminho de hoje para assinatura diferente) e `test_paginacao_ordem_nova_sem_buraco` (3 páginas de 2 cobrem os 6 vídeos sem repetir).
  - `test_videos_lista_fluxos_para_o_filtro`.
  - `test_resumo_compara_inscritos_e_comentarios` e `test_resumo_em_cache_antigo_sem_as_chaves`.
  - `test_cursor_sobrevive_a_coleta_em_andamento`: com ordem `views_d7`, gravar `coletado_em` novo num vídeo entre duas páginas não invalida o cursor.
  - `test_mesmo_d7_em_todas_as_telas` (teste cruzado, Decisão 11): para o mesmo cenário, `views_d7` do catálogo == `totais.views` do histórico em `d7` == `valores.views_d7` do ponto em `/fluxos/analise`; `mediana_formato.valor` do histórico == `canal.mediana_d7` da análise == `mediana_canal` do placar em `/mente/experimentos`.
- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Passa; `test_cursor_rejeita_catalogo_ou_ordem_atualizados` continua passando.
- [ ] **Step 5: Commit** `feat: catalogo com formato, fluxo, d7 e abertura; indicadores do canal`

---

### Task 7: Mente — `detalhe_video` com o histórico

**Files:**
- Modify: `src/forge/services/mente_canal_ferramentas.py` (leitor real de `detalhe_video` e descrição)
- Test: `tests/services/test_mente_canal_ferramentas.py`

**Interfaces:**
- Consumes: Task 5 (`historico_video`).
- Produces: a saída de `detalhe_video` ganha `historico` compacto: `{formato, duracao_s, abertura, abertura_segundos, d7: {views, views_engajadas, percentual_assistido, comentarios_mil, curtidas_mil, inscritos_mil, origem}, d28: {...}, curva: [proporção nos pontos 5, 10, …, 100], trafego: [{rotulo, views}] (até 5), coletado_em}`. A retenção ao vivo de 100 pontos sai da saída (fica o histórico). O JSON inteiro fica em até `LIMITE_JSON_DETALHE = 7000` caracteres, descartando primeiro os dias mais antigos de `serie`, depois `observacoes`, e a saída diz `cortados` (nunca o corte genérico no meio do JSON). Assinatura de `LeitoresMente.detalhe_video` inalterada.

- [ ] **Step 1: Testes que falham**
  - `test_detalhe_video_traz_historico_compacto`: `curva` com 20 posições, taxas nulas abaixo de 100 views.
  - `test_detalhe_video_cabe_sem_cortar_o_json`: relatório com 400 dias → `json.loads` da saída funciona, tamanho ≤ 7000, `cortados > 0`.
  - `test_detalhe_video_desconhecido_recusa` continua passando.
- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Passa.
- [ ] **Step 5: Commit** `feat: detalhe_video da Mente com historico compacto`

---

### Task 8: Base de gráficos — pendências do Projeto 1

**Files:**
- Modify: `web/components/graficos/tabela-dados.tsx` (ou o arquivo de `TabelaDados`), `web/components/graficos/grafico-colunas.tsx`, `web/components/graficos/grafico-linha.tsx`, `web/components/graficos/eixos.tsx` se o corte de rótulo morar lá
- Test: os `*.test.tsx` vizinhos

**Interfaces:**
- Produces: `TabelaDados` aceita `ordem?: {coluna: string, sentido: Sentido}` controlada (com `ordem`, a seta segue a prop e um clique só chama `aoOrdenar`). Linha clicável: o `<tr>` deixa de ter `tabIndex` (o clique do mouse em qualquer ponto da linha continua); a parada de teclado é um controle dentro da primeira célula — se a primeira coluna não tem `celula` própria, a tabela embrulha o texto num `<button type="button">` que chama `aoClicarLinha`; se tem `celula` (link do título no catálogo, botão do nome em Fluxos), o controle dela é a parada e a tabela não embrulha nada, para não aninhar elementos interativos. Eixo X de `GraficoColunas` e `GraficoLinha`: um rótulo que encostaria no anterior desenhado (pela `larguraDeTexto`, com folga de 4 px) é omitido; o último sempre fica, e quem sai é o vizinho dele. `GraficoColunas` e `Minigrafico` aceitam valores negativos: linha do zero desenhada quando o domínio cruza zero, coluna negativa desce a partir dela, dica e tabela mostram o sinal.

- [ ] **Step 1: Testes que falham**
  - `ordem controlada não reordena localmente e mostra a seta da prop`; trocar a prop troca a seta.
  - `linha clicável é alcançável por um botão e Enter nele abre`; o `<tr>` não tem `tabindex`.
  - `rótulos do eixo X não se sobrepõem em 240 px` (colunas e linha), e o último rótulo está presente.
  - `coluna negativa desce da linha do zero` (`GraficoColunas` com valores −2, 0 e 5) e `minigráfico com negativos não sai da caixa`.
  - `célula com link própria não ganha botão em volta` (um só elemento focável na linha).
- [ ] **Step 2:** `cd web; npx vitest run components/graficos` falha.
- [ ] **Step 3:** Implementar (ajustar os usos atuais em `fluxos.tsx` e `linha-do-tempo.tsx` se a mudança de foco da linha exigir).
- [ ] **Step 4:** `npx vitest run`, `npx tsc --noEmit` e `npx eslint .` sem erro novo (base: 1 erro e 8 avisos conhecidos).
- [ ] **Step 5: Commit** `feat(painel): tabela com ordem controlada, linha acessivel e eixo sem colisao`

---

### Task 9: Tela Fluxos — público por métrica, retenção por fluxo e alvo

**Files:**
- Modify: `web/lib/fluxos.ts` (tipos e funções puras), `web/components/fluxos.tsx`
- Test: `web/lib/fluxos.test.ts`, `web/components/fluxos.test.tsx`

**Interfaces:**
- Consumes: Tasks 1, 3, 8.
- Produces: em `web/lib/fluxos.ts`, `METRICAS_PUBLICO` (a mesma lista ordenada da Decisão 1), `type MetricaPublico = (typeof METRICAS_PUBLICO)[number]`, `type MetricaAlvo` (as cinco) e `ROTULOS_METRICA: Record<MetricaPublico, {nome, unidade, formatar}>` (views D+7, % assistido D+7, retenção na abertura, comentários por mil, curtidas por mil, inscritos por mil); `linhasPublico(fluxos, fuso, metrica)` usa `valores[metrica]` e a mediana do fluxo daquela métrica; `referencia` do `GraficoFaixa` = `canal.metricas[metrica]` (só com `mediana` não nula). `fontesFluxos.definirAlvo(canal, fluxo_id, versao, alvo)` (PUT da Task 1).

- [ ] **Step 1: Testes que falham**
  - Seletor de métrica (`FiltrosPainel` ou segmentado) com as seis, começando na métrica-alvo efetiva do fluxo escolhido; trocar a métrica troca título, unidade, pontos, referência e tabela gêmea.
  - "Retenção por fluxo" (`GraficoLinha`): só com `formato=longo`; fluxo com mediana → uma série em destaque (`var(--mark)`) e a do canal em neutro (`var(--mark-neutral)`); fluxo com 2 vídeos → duas séries `fina` e nenhuma mediana; tabela gêmea com os 100 pontos em passos de 10; eixo X em % do vídeo.
  - Detalhe: controle "Métrica-alvo" (opções do conjunto de cinco mais "Do código"), salvar chama `definirAlvo` e atualiza a tela; falha mostra mensagem e mantém o valor anterior; o bloco de público do detalhe abre na métrica-alvo.
  - Dado parcial: fluxo sem nenhum valor na métrica escolhida aparece com "sem dados" na linha, sem ponto.
- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar (ler o guia do Next 16 antes).
- [ ] **Step 4:** `npx vitest run`, `npx tsc --noEmit`, `npx eslint .` sem erro novo.
- [ ] **Step 5: Commit** `feat(painel): fluxos com publico por metrica, retencao e metrica-alvo`

---

### Task 10: Vídeos e insights (canal)

**Files:**
- Modify: `web/lib/insights.ts` (tipos: `Dia` com as colunas novas, `VideoCatalogo` com os campos da Task 6, `Resumo.comparacao` ampliada), `web/components/insights-canal.tsx`, `web/components/leitura-insights.tsx` (`SerieDiaria`, `nomes`)
- Test: `web/components/insights-canal.test.tsx`, `web/components/leitura-insights.test.tsx`

**Interfaces:**
- Consumes: Tasks 6 e 8.

- [ ] **Step 1: Testes que falham**
  - Indicadores (`Indicadores`/`Indicador` com `serie` para o minigráfico e `variacao`): views, minutos, inscritos líquidos, comentários; relatório sem `inscritos_liquidos` mostra "—" e sem variação. Inscritos líquidos negativos aparecem com sinal; período anterior 0 ou negativo mostra a diferença absoluta ("+3 contra o período anterior"), nunca percentual.
  - `SerieDiaria` com seletor de métrica (views, views engajadas, minutos, inscritos líquidos, comentários, curtidas; as métricas ausentes no relatório não aparecem no seletor); período que contém 16/11/2026 marca a coluna desse dia (`destaque` com o texto "Contagem de views mudou"); a tabela gêmea tem as colunas da métrica escolhida.
  - Ranking em `GraficoBarrasOrdenadas` (5 mais vistos do período, com tabela gêmea).
  - Catálogo em `TabelaDados` com `ordem` controlada pela URL: colunas publicação, título, formato, fluxo, views do período, views D+7, % assistido, retenção na abertura, comentários; clicar num cabeçalho ordenável troca `ordem` na URL e volta à primeira página; filtros formato e fluxo (opções de `fluxos` da resposta) na URL; "—" em valor ausente; linha abre a página do vídeo.
  - "Fontes e cobertura" mostra `observacoes_metricas` com nomes em português.
- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar (guia do Next 16; o estado continua na URL como hoje).
- [ ] **Step 4:** `npx vitest run`, `npx tsc --noEmit`, `npx eslint .` sem erro novo.
- [ ] **Step 5: Commit** `feat(painel): videos e insights do canal sobre a base de graficos`

---

### Task 11: Página do vídeo

**Files:**
- Modify: `web/lib/insights.ts` (tipo `HistoricoVideo` e a busca da rota da Task 5), `web/components/insights-video.tsx`
- Test: `web/components/insights-video.test.tsx`

**Interfaces:**
- Consumes: Tasks 5 e 8; a rota antiga `GET /videos/{id}` continua para cabeçalho, pauta de origem, medição manual e `Atualizacao`.

- [ ] **Step 1: Testes que falham**
  - Seletor de período "7 primeiros dias", "28 primeiros dias", "Desde a publicação" (na URL, `periodo`), com o intervalo de datas ao lado e "janela ainda aberta" quando `fechado` é falso.
  - Indicadores: views com "N× a mediana dos longos (M)" só quando há `razao`; retenção na abertura ("Ainda assistindo aos 30 s" / "aos 3 s"); duração média com o % do vídeo quando há duração; minutos; comentários com as curtidas no detalhe; `origem: "dias"` mostra "soma dos dias".
  - Retenção em `GraficoLinha`: X em segundos do vídeo quando há duração (senão % do vídeo); marcador da abertura; `secoes` como faixas rotuladas; nota "Com N views, cada degrau da curva é uma ou duas pessoas" quando views < 100; tabela gêmea; sem curva → estado vazio "Curva ainda não coletada".
  - Views por dia em `GraficoColunas` com tabela gêmea; em "Desde a publicação" com dias antes e depois de 16/11/2026, a coluna desse dia leva a marca "Contagem de views mudou". Origem do tráfego em `GraficoBarrasOrdenadas` com os rótulos em português e o período lido.
  - A tabela de retenção em `<details>` não existe mais; "Pauta de origem" e as medições manuais continuam.
- [ ] **Step 2:** falha.
- [ ] **Step 3:** Implementar, conferindo a tela-modelo `tela-video.html` (o texto deste plano vence onde discordarem).
- [ ] **Step 4:** `npx vitest run`, `npx tsc --noEmit`, `npx eslint .` sem erro novo.
- [ ] **Step 5: Commit** `feat(painel): pagina do video com retencao, trafego e periodos`

---

### Task 12: Documentação e portões finais

**Files:**
- Modify: `CLAUDE.md`

- [ ] **Step 1:** Escrever a partir do código: em "Mente do canal, Fase 3" (métrica-alvo, v20, placar ampliado, rota `PUT .../alvo`, `criar_fluxo` com alvo), em "Análise por fluxo" (público por métrica, `canal.metricas`, `retencao`), em "Histórico de métricas por vídeo" (formatos completados pela coleta, prioridade de jovens, rota `historico`, catálogo ampliado, indicadores do canal, `detalhe_video`), em "Gráficos do painel" (`ordem` controlada, linha acessível, eixo sem colisão, quem usa a base) e uma subseção curta "Vídeos e insights" com as telas do canal e do vídeo.
- [ ] **Step 2:** `uv run pytest -q` (só a falha antiga conhecida) e, em `web/`, `npx vitest run`, `npx tsc --noEmit`, `npx eslint .`.
- [ ] **Step 3: Commit** `docs: audiencia por fluxo e videos e insights`

---

### Aceite de quem conduz o plano

Cópia do banco de produção (backup somente leitura) e cópia do token, com `acesso_canais.credencial` da cópia apontando para a cópia do token; cliente OAuth do Studio por variável de ambiente; API da worktree (8775) e painel (`next dev`, 3110) apontando para a cópia; agendador da Mente desligado; sem worker. A produção ainda está na v18, então a cópia sobe para a v20 e precisa de uma coleta: rodar "Atualizar números" e uma coleta pelas telas (consulta só de leitura, como a do P4; a autorização gravada foi para o P4, então pedir o sinal do criador antes de rodar). Conferir no navegador (Playwright, Chromium instalado), em 1440 px e 390 px:

- Fluxos: seletor de métrica abre na métrica-alvo; "Retenção por fluxo" no longo e ausente no Short; definir alvo no detalhe e ver o evento na cópia.
- Vídeos e insights: indicadores com variação, série com seletor, catálogo ordenado por views D+7 e por abertura com paginação, filtros formato e fluxo, ranking.
- Vídeo: um longo e um Short, nos três períodos; números de D+7 iguais aos do placar e do catálogo; faixas de seção num vídeo montado.
- Nenhuma tela espera o YouTube (tempo das rotas novas abaixo de 1 s); foco por teclado no seletor, no gráfico e na tabela.

Apagar a cópia do banco e do token ao terminar e registrar cota gasta.

---

## Registro da execução (2026-12-05)

Tarefas 1 a 12 feitas (commits `c35e65d`..`3baf8f5`), onda de correção da revisão final (`28aff49`, `851647a`) e dois ajustes visuais do aceite (`91869e6`).

### Decisões tomadas na execução

1. **Placar compacto da Mente em listas.** As métricas novas e a abertura vão como `[amostra, mediana, razão]`, só em D+7; o D+28 compacto fica sem `mediana_canal` e `pct_mediana`; a legenda está nas descrições de `placar_experimentos` e `analise_fluxos` e no prompt de sistema. A forma de dicionário, mesmo arredondada, passava de 8000 caracteres com 6 a 9 versões em dois formatos. O `placar()` completo, que o painel lê, não mudou.
2. **Guarda de tamanho dentro das ferramentas** `placar_experimentos` e `analise_fluxos` (`limitar_versoes`, 7000): descarta versões inteiras (não atuais sem runs, rebaixadas, outras não atuais, atuais; menos runs primeiro) e devolve `cortados`. Não fica em `placar_compacto()`, que também alimenta a decisão de promoção e o contexto do ciclo.
3. **Decisão de promoção sem `NaN%`.** O painel de decisões lê o placar compacto novo e o antigo (guardas `!= null`, `BlocoCompacto`).
4. **Mediana do formato inclui o próprio vídeo**, como a `mediana_canal` do placar (`mediana_views_do_canal`, função comum). O plano trazia números de teste que a deixavam de fora; corrigido para a Decisão 11.
5. **Abertura com 4 casas** nas medianas do placar e de `canal.metricas` (a compacta da Mente fica com 2).
6. **Variação com diferença absoluta** quando o período anterior ou o atual é zero ou negativo (inscritos líquidos), nunca um percentual sobre base não positiva.
7. **Marca de 16/11/2026 só em views e minutos**, como linha tracejada com o rótulo no alto do gráfico (o rótulo antigo caía sobre o eixo numa coluna zerada).
8. **Faixas da retenção pelo nome da seção** (Gancho, Tensão, Filósofo…), com o título do capítulo na dica.
9. **`detalhe_video` com um número só**: `janelas` guarda só as medições manuais; D+7 e D+28 vêm de `historico`. A taxa por mil só sai quando numerador e views têm a mesma origem.
10. **Selo de fluxo da página do vídeo** lido do `historico` (a rota antiga devolve a linha crua do catálogo).
11. **Procedência "Medição manual"** quando a janela do vídeo é manual; período lido sem linhas vale zero nas contagens e a nota conta só as linhas gravadas.
12. **Coleta das telas**: os formatos são completados antes de coletar; a prioridade de vídeos novos usa até metade do teto, e o vídeo que falha vai para o fim da fila (P4).

### Pendências

- **Tarefa 7 do P4** (impressões e CTR pela Reporting API), quando o criador ativar a API.
- **Menores deixados**: tipo `HistoricoVideo.inicio` aceita só texto (o backend pode mandar nulo); a rota `historico` não tem o corte por `sem_autorizacao`/`reconectar` da rota do vídeo (só banco, inofensivo); indicadores da página do canal sem linha de fonte (a data aparece pela Atualização); "mais antiga" na guarda de versões é aproximada por menos runs; `historico_video` importa um auxiliar privado do repositório do catálogo.
- **Não conferido**: leitor de tela; Safari/Firefox.

### Aceite (2026-12-05)

Cópia do banco de produção e do token (`acesso_canais.credencial` da cópia apontando para a cópia do token), API da worktree na 8775 e `next dev` na 3110 apontando para ela, agendador da Mente desligado, sem worker; autorização do criador para a leitura real no mesmo dia. Cópias apagadas ao fim.

- **Dados**: 5 chamadas de "Atualizar números" (≈ 21 s cada, prazo de 20 s) e 2 coletas forçadas pelas telas: 53 vídeos coletados, 29 com abertura, 58 formatos, 79 de 88 janelas com as métricas novas. Cota da Data API ≈ 10 unidades no total (formatos e catálogo); leitura no Analytics. Nada escrito no YouTube.
- **Um número só**: o longo `EXE3AUjKywQ` tem views D+7 = 42 no catálogo, no histórico e no ponto da análise de Fluxos; a mediana dos longos = 16 no histórico, na análise e no placar (Shorts: 45).
- **Tempos**: `historico` e o catálogo em 0,05 s; `fluxos/analise` em 1,7 s (cálculo frio). O primeiro carregamento da página do canal levou 9 s, compilação do `next dev`.
- **Fluxos**: seletor de métrica; "Retenção por fluxo" no longo (Padrão com 5 vídeos contra o canal com 6) e ausente no Short; métrica-alvo salva no detalhe do fluxo Comentários com o aviso "Métrica-alvo salva.", o foco de volta ao seletor e os eventos `fluxo_alvo_definido` gravados (e desfeitos).
- **Vídeos e insights**: indicadores com minigráfico (sem variação, porque a fonte ainda não cobria todo o período), série com seletor, ranking em barras, catálogo ordenado por views D+7 pela URL, colunas de formato, fluxo, D+7, % assistido e abertura (Shorts acima de 100%).
- **Vídeo**: longo e Short nos três períodos, com a procedência certa em cada um ("janela fechada de 7 dias", "soma dos dias lidos" no D+28 ainda aberto); abertura 39% aos 30 s no longo e 122% aos 3 s no Short; faixas das nove seções num longo montado; origem do tráfego em português.
- **390 px**: canal, vídeo e Fluxos sem rolagem horizontal.
- **Achados corrigidos no aceite**: o rótulo da marca de 16/11 sobre o eixo e os rótulos das faixas cortados (Decisões 7 e 8).
