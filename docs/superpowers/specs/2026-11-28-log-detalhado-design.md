# Log detalhado: chamadas ao modelo e Atividade

Data: 2026-11-28

## Intenção

O criador quer acompanhar pelo painel tudo o que uma run faz, sem abrir terminal
nem arquivo. Duas coisas concretas:

1. **Ver as perguntas e os retornos do modelo**: para cada chamada, o prompt
   enviado (sistema e usuário), a resposta, o raciocínio quando o provider o
   devolve, a duração e os tokens.
2. **Atividade mais detalhada**: as etapas que hoje ficam caladas passam a dizer
   o que estão fazendo, e cada linha da Atividade pode ser aberta para mostrar o
   detalhe.

## Como está hoje

- O filho de cada etapa emite JSONL no stdout
  ([executors/entrypoint.py](../../../src/forge/executors/entrypoint.py), `emit`);
  o worker passa o payload pelo `redactor`, projeta e grava em `events`
  ([services/worker.py](../../../src/forge/services/worker.py), `_event_sink`);
  o SSE `/api/events/stream` leva ao `ActivityDock`
  ([web/components/activity-dock.tsx](../../../web/components/activity-dock.tsx)),
  que mostra hora, `kind` e mensagem das últimas 120 linhas, sem abrir nada.
- Medido na run `9386b2e7`: `pesquisa` ficou 77 s com um único `stage.progress`;
  `roteiro` ficou 3 min sem nenhum evento entre `stage.started` e os
  `artifact.created` finais (tema/research/plan/write por seção/review não
  aparecem); `plano_midia` ficou 3 min calado e depois soltou 128 `item.planned`
  de uma vez. Áudio, imagens e montagem já emitem por item.
- Quase toda chamada ao modelo das runs passa por `invoke_structured`
  ([llms/model.py](../../../src/forge/llms/model.py)): agentes `tema`, `research`,
  `plan`, `write`, `review`, `midia`, `embalagem`, `editorial`, `pauta`,
  `propostas_short` e `fluxos.py`. Hoje ela só grava o raciocínio em
  `progresso.jsonl`, e só quando existe e quando recebe `run_dir` — nenhum
  chamador passa `run_dir`. Prompt e resposta se perdem.
- O `structlog` do filho vai para o stderr e é descartado (só 4 KB finais
  sobrevivem, e só na falha).

## Objetivos

- Toda chamada ao modelo feita dentro de uma etapa de run fica registrada por
  inteiro, junto da run, e pode ser lida no painel.
- A Atividade recebe um evento leve por chamada ao modelo e eventos de progresso
  nas etapas hoje caladas (`pesquisa`, `roteiro`, `plano_midia`).
- Cada linha da Atividade abre para mostrar o payload; linha de chamada ao
  modelo abre o detalhe da chamada.
- A Atividade filtra por etapa e por nível.

## Não-objetivos

- Chamadas fora de run: Board criativo, lotes de Shorts derivados, Mente do
  canal (que já tem a aba Log própria). Ficam para depois.
- Consulta entre runs ("todas as reviews reprovadas"). Não há tabela nova.
- Encaminhar o `structlog` do filho para o painel.
- Editar ou reenviar um prompt pelo painel.

## Anti-objetivos

- O SSE e a tabela `events` não podem passar a carregar prompts inteiros: o
  painel não pode ficar pesado para quem só quer ver o andamento.
- Registrar uma chamada nunca pode derrubar a etapa. Disco cheio, JSON que não
  serializa ou falha de escrita viram log de aviso e a chamada segue.
- Nada de segredo no arquivo: o conteúdo gravado passa pelo mesmo `redactor`
  do worker.

## Abordagens consideradas

- **A. Tudo dentro do evento.** `llm.call` com prompt e resposta inteiros.
  Simples, sem rota nova; mas um prompt tem 10 a 30 KB, a escrita faz ~9
  chamadas por rodada, e a tabela `events` e o SSE passariam a carregar
  megabytes. Descartada.
- **B. Arquivo por chamada + evento leve.** Escolhida pelo criador. Conteúdo
  inteiro em arquivo dentro da run; o evento leva só o resumo; uma rota devolve
  o arquivo quando o criador abre.
- **C. Tabela nova no SQLite.** Permitiria consulta entre runs, mas exige
  migração e faria o conteúdo grande atravessar o stdout do filho até o worker.
  Sem uso para consulta entre runs agora. Descartada.

## Desenho

### 1. Registro das chamadas (filho)

Um registrador de chamadas por processo de etapa, guardado num `ContextVar`
(módulo novo, sugestão `services/chamadas_modelo.py`):

- O entrypoint ([executors/entrypoint.py](../../../src/forge/executors/entrypoint.py))
  instala o registrador antes de chamar o executor, com `run_dir`, nome da etapa
  e o `emit`. Fora de uma etapa (CLI `forge roteiro`, API, testes) não há
  registrador e nada muda — exceto o CLI, que pode instalar um registrador sem
  `emit` para gravar os arquivos (decisão do builder; não é exigido).
- `invoke_structured` envolve a chamada: mede o tempo, captura as mensagens
  enviadas, a resposta crua (`raw`), o objeto `parsed` serializado, o raciocínio
  (`extract_thinking`), tokens (`usage_metadata` quando houver), o
  `max_tokens` de cada tentativa e o desfecho. Uma entrada por chamada lógica;
  as tentativas de dobrar o orçamento (`finish_reason == "length"`) entram como
  lista `tentativas` dentro da mesma entrada.
- Chamada que levanta exceção também é registrada, com `desfecho: "erro"` e a
  mensagem, e a exceção segue para quem chamou.
- **Rótulo da chamada**: `etapa` (etapa do Studio), `no` (nó do grafo quando
  houver: `tema`, `research`, `plan`, `write`, `review`) e `subfase` (ex.:
  nome da seção na escrita, `juiz_relevancia`, `queries`). Os chamadores que
  já passam `etapa`/`subfase` a `invoke_structured` continuam; o nó do grafo vem
  de um `ContextVar` posto por `com_wrapper`
  ([orchestration/graph.py](../../../src/forge/orchestration/graph.py)), para não
  mexer na assinatura de cada agente. A escrita por seção passa o nome da seção
  como `subfase`.
- Modelo e provider: lidos do objeto de modelo quando disponíveis (`model_name`
  / `model`), mais `provider` das `Settings`. O revisor em outro provider
  aparece com o provider dele.

**Arquivo**: `<run_dir>/chamadas/NNN-<etapa>-<no-ou-subfase>.json`, `NNN`
sequencial com três dígitos, contado pelos arquivos existentes (a run pode ser
retomada e a etapa refeita: a numeração continua, nunca sobrescreve). Escrita
por arquivo temporário + `os.replace`. Conteúdo:

```json
{
  "id": "007",
  "etapa": "roteiro",
  "no": "write",
  "subfase": "Gancho",
  "rodada": 1,
  "tentativa_etapa": 1,
  "provider": "claude",
  "modelo": "claude-sonnet-5-5",
  "inicio": "2026-11-28T10:02:14+00:00",
  "duracao_ms": 18234,
  "desfecho": "ok",
  "erro": null,
  "tokens": {"entrada": 11840, "saida": 2210},
  "tentativas": [{"max_tokens": 4000, "finish_reason": "stop"}],
  "mensagens": [{"papel": "system", "conteudo": "..."}, {"papel": "user", "conteudo": "..."}],
  "resposta": "texto cru do modelo",
  "estruturado": {"...": "parsed serializado"},
  "raciocinio": "..."
}
```

Sem truncamento no arquivo (é o motivo de existir). `rodada` vem de `rounds`
no state quando o nó a tiver; `tentativa_etapa` é o `attempt` do `stage_run`.

### 2. Evento leve (`llm.call`)

Depois de gravar o arquivo, o registrador emite pelo `emit` da etapa:

- `kind="llm.call"`, `level="info"` (ou `"error"` quando `desfecho="erro"`).
- `message`: frase curta legível, ex.: `write · Gancho · 18 s · 2.210 tokens`.
- `payload`: `{chamada_id, arquivo (relativo à run), etapa, no, subfase, rodada,
  provider, modelo, duracao_ms, tokens, desfecho, previa}`, com `previa` = até
  280 caracteres da resposta (ou do erro). Nunca prompt inteiro.

`ChildEventProjector` já ignora kinds que não conhece; `llm.call` não projeta
estado.

### 3. Progresso nas etapas caladas

Eventos `stage.progress` (kind existente), emitidos pelo filho:

- **roteiro**: `com_wrapper` emite ao entrar e ao sair de cada nó, com payload
  `{no, rodada, passos, fase: "inicio"|"fim", resumo}`. Resumos ao sair:
  - `tema`: tema escolhido.
  - `research`: nº de passagens e se foi pesquisa dirigida (handoff).
  - `plan`: tese e eixo.
  - `write`: seções reescritas nesta rodada e total de palavras; handoff
    `falta_pesquisa` vira mensagem própria.
  - `review`: aprovado/reprovado, nº de notas, seções citadas, `verificar`
    não vazio.
  - Decisão de `rotear` (próximo nó, ou fim por aprovação / `max_review_rounds`
    / `max_passos`) também vira linha.
  O `emit` chega a `com_wrapper` pelo mesmo `ContextVar` do registrador (sem
  registrador, sem emissão: o CLI continua como está).
- **plano_midia**: um `stage.progress` por seção ao começar e ao terminar os
  beats (`{secao, beats}`), antes dos `item.planned`.
- **pesquisa**: um por consulta ao acervo (`{query, passagens}`) e um para o
  veredito do juiz (`{recebidas, aprovadas}`), além do que já existe.

As chamadas ao modelo dessas etapas já aparecem como `llm.call`; os
`stage.progress` são o fio entre elas.

### 4. API

Rotas novas em [api/routes/events.py](../../../src/forge/api/routes/events.py)
ou um módulo próprio, sob `autorizar_producao` e o canal da run:

- `GET /api/runs/{run_id}/chamadas` — lista as entradas de `<run>/chamadas/`
  sem `mensagens`, `resposta`, `estruturado` e `raciocinio` (só metadados +
  tamanhos em caracteres de cada campo), em ordem de `id`.
- `GET /api/runs/{run_id}/chamadas/{chamada_id}` — a entrada inteira.
  `chamada_id` validado por `^\d{3,}$`; o caminho é montado a partir do
  diretório da run e do id, procurando o arquivo `NNN-*.json`, nunca a partir
  de texto vindo do cliente. Arquivo ausente: 404 `chamada_nao_encontrada`;
  JSON ilegível: 409 `chamada_ilegivel`.

Run sem pasta `chamadas/` (runs antigas) devolve lista vazia.

### 5. Painel

**Atividade** ([activity-dock.tsx](../../../web/components/activity-dock.tsx)):

- Cada linha mostra a etapa (do `stage_run`, se o evento a tiver — ver
  "Deixado ao builder") e pode ser expandida: payload formatado em chave/valor;
  linha `llm.call` mostra a prévia e o botão **Ver chamada**.
- Filtros: etapa (todas / uma) e nível (tudo / avisos e erros). Somam-se ao
  "Em foco" existente.
- `item.planned` em rajada é agrupado numa linha (`128 itens planejados`) que
  expande, para não empurrar o resto para fora das 120 linhas.
- Ao entrar em "Em foco", o dock completa o histórico da run com
  `GET /api/runs/{id}/events` (paginado), já que o SSE só segura 200 eventos.

**Detalhe da chamada**: painel lateral ou modal aberto por **Ver chamada** e
pela aba nova **Chamadas** em
[run-outputs.tsx](../../../web/components/run-outputs.tsx) (lista por etapa e
nó, com duração, tokens e desfecho). O detalhe mostra cabeçalho (etapa, nó,
seção, rodada, provider/modelo, duração, tokens, tentativas) e seções
recolhíveis: Sistema, Usuário, Resposta, Estruturado (JSON indentado),
Raciocínio. Texto em fonte monoespaçada com quebra de linha, botão copiar em
cada seção. Campo vazio não aparece.

Esboço:

```
Atividade                         [Etapa: todas ▾] [Tudo ▾]
10:01:20  roteiro  stage.progress  plan · tese definida · eixo cosmologia
10:02:14  roteiro  llm.call        write · Gancho · 18 s · 2.210 tokens   ▸
   └ "Você já olhou para o céu e..."                      [Ver chamada]
10:04:02  roteiro  stage.progress  review r1 · reprovado · 3 notas (Gancho, Espelho)
```

## Restrições

- Payload de evento continua pequeno; prompt inteiro nunca entra em `events`.
- O registro é melhor esforço: qualquer falha dele é `logger.warning` com
  `etapa`/`no` e a chamada ao modelo segue intacta.
- O conteúdo do arquivo passa pelo `redactor` antes de gravar. O redactor hoje
  vive no worker (pai); o filho precisa de uma instância equivalente.
- Logs em `structlog` key=value, nomes de domínio em português, como o resto do
  projeto.
- Testes sem rede, com modelo falso (`tests/` existentes de `invoke_structured`,
  graph e executores).

## Decisões tomadas na revisão do desenho

Decididas pelo autor da spec, não pelo criador. Ele pode corrigir qualquer uma.

1. **Três caminhos de chamada, todos registrados**: `invoke_structured`, as
   chamadas diretas a `model.invoke` em
   [agents/research.py](../../../src/forge/agents/research.py)
   (`_consultar_queries` e a síntese) e `invoke_with_thinking`. O jeito mais
   simples é um helper do registrador (`registrar_chamada(...)` como gerenciador
   de contexto) usado pelos três; os dois `model.invoke` do research passam a
   chamar o helper com `subfase="queries"` / `"sintese"`. O critério é "toda
   pergunta e retorno do modelo numa etapa de run": chamada nova que não passe
   por um desses caminhos também deve usar o helper.
2. **Providers por assinatura (`claude`, `codex`)**: os adaptadores
   ([llms/claude.py](../../../src/forge/llms/claude.py),
   [llms/codex.py](../../../src/forge/llms/codex.py)) já preenchem
   `usage_metadata`, `response_metadata.model_name` e `finish_reason`. Não há
   mudança neles. Todo campo da entrada é lido de forma tolerante: o que o
   provider não devolve fica `null` (raciocínio quase sempre ausente nesses
   dois), nunca erro.
3. **Mensagens gravadas = as que o forge montou**: a lista `messages` passada à
   chamada, mais o nome do schema estruturado (`schema: "Roteiro"` etc.). A
   camada que o LangChain ou o adaptador acrescenta por baixo (instrução de
   JSON, arquivo de sistema do `claude -p`) não é capturada. Capturar o prompt
   "do fio" exigiria callback por provider, fora do escopo.
4. **`no` e `rodada` pelo `ContextVar`**: `com_wrapper` põe `no` e `rodada`
   (`state["rounds"]`, lido antes de estreitar pelo `LE`) no mesmo `ContextVar`
   durante o nó e o limpa ao sair. O entrypoint põe `tentativa_etapa` (do
   snapshot) ao instalar o registrador.
5. **Etapa no evento público**: `event_payload`
   ([api/sse.py](../../../src/forge/api/sse.py)) e o histórico
   `GET /runs/{id}/events` passam a trazer `stage` (nome da etapa, resolvido pelo
   `stage_run_id` na consulta), e `StudioEvent` em
   [web/lib/contracts.ts](../../../web/lib/contracts.ts) ganha o campo. O painel
   não resolve isso sozinho. Evento sem `stage_run_id` vem com `stage: null`.
6. **Redactor no filho**: o filho monta `Redactor(settings.secret_values())`
   com as `Settings` que ele já relê do `.env`. O redactor limpa segredos
   conhecidos. Texto do acervo e dados do canal no prompt são esperados e ficam.
7. **Numeração `NNN`**: criação exclusiva (`open(..., "x")` no nome final, ou
   temporário + `os.link`), com nova tentativa no número seguinte em
   `FileExistsError`. Sem `FileLock`: hoje só uma etapa que chama modelo roda
   por vez numa run, e a tentativa nova cobre retomada sobreposta.
8. **Progresso de `pesquisa` e `plano_midia`**: emitido no ponto onde acontece,
   por um helper do mesmo `ContextVar` (`emitir_progresso(mensagem, **payload)`),
   que não faz nada sem registrador instalado. As assinaturas dos agentes ficam
   como estão.

## Deixado ao builder

- Nome e local exato do módulo do registrador e dos `ContextVar`.
- Se o CLI `forge roteiro` também grava `chamadas/` (útil, não exigido).
- Se `progresso.jsonl` é mantido ou aposentado. Recomendação: manter por ora
  (outros leitores podem depender dele) e parar de duplicar o raciocínio lá
  quando o registrador estiver ativo.
- Visual exato da expansão e do detalhe, seguindo os estilos de
  [web/app/globals.css](../../../web/app/globals.css) já usados no dock e nas abas
  da run.
