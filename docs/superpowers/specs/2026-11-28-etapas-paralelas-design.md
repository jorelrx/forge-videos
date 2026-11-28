# Etapas paralelas: Áudio e Imagens ao mesmo tempo quando a imagem é por assinatura

Data: 2026-11-28

## Intenção

Uma run do Studio roda hoje as oito etapas em fila estrita (`preparacao → pesquisa → roteiro → plano_midia → audio → imagens → montagem → validacao`). Quando as imagens saem pela assinatura do Codex, a etapa Imagens não usa CPU nem GPU local: espera a rede. Ainda assim ela espera o TTS terminar na GPU para começar, e o TTS espera nada dela. O criador quer que trabalho por assinatura, que não disputa recurso local, seja adiantado em paralelo ao trabalho local, para o vídeo ficar pronto mais cedo.

Escopo decidido pelo criador: **só dentro do mesmo vídeo**. Paralelismo entre runs da fila fica fora.

Caminho decidido pelo criador: **etapas paralelas de verdade** (Áudio e Imagens em `running` ao mesmo tempo, cada uma com seu progresso real no painel), e não um processo de adiantamento escondido atrás da etapa Áudio.

## Situação atual (o que o desenho toca)

- `StudioWorker.run_once` ([services/worker.py](../../../src/forge/services/worker.py)) pega uma etapa (`_primeira_nao_concluida`: a primeira não `succeeded`, e só se estiver `pending`), executa-a de forma síncrona por `StageProcessExecutor` (um processo filho por etapa) e fecha com `_finish_stage`, que muda etapa **e** run na mesma transação.
- Dependência entre etapas é implícita pela ordem: `dependentes_de(stage) = ETAPAS[index:]` ([domain/operacao.py](../../../src/forge/domain/operacao.py)). `request_retry_stage` e `OperacaoRepository.invalidate_from_stage` / `invalidate_artifacts` usam isso. Hoje refazer o Áudio invalida as Imagens sem motivo.
- Pausa só é aplicada entre etapas ou no fim de uma (`_pause_before_stage`, ramo de pausa de `_finish_stage`). Nenhuma etapa é pausada no meio.
- Órfã: `_orphan_running_stage` e `ControlPlaneService.interrupt_orphan_stage` assumem **uma** etapa `running`. `OperacaoRepository.interrupt_expired` marca **uma** etapa corrente por run (`next(...)`).
- `request_resume` reseta só a **primeira** etapa `paused`/`failed`/`interrupted`.
- `RunDetail.current_stage` ([api/contracts.py](../../../src/forge/api/contracts.py)) é um valor só; [web/components/active-run.tsx](../../../web/components/active-run.tsx) mostra uma etapa corrente.
- Imagens dependem só de `video/midia.json` (e de `embalagem.json` para a thumbnail). Áudio depende só do plano de mídia. Só a Montagem precisa dos dois. Os dados já permitem rodar Áudio e Imagens juntas.
- `ImageExecutor._generate` já pula o broker com `image_provider == "codex"`. `montar_broker` ([gpu/liberadores.py](../../../src/forge/gpu/liberadores.py)) não marca `imagem` como `sem_gpu` nesse caso.
- `image_provider` não vai no `config_snapshot`: pai e filho leem de `Settings`.

## Objetivos

1. Com `image_provider == "codex"`, Áudio e Imagens da mesma run rodam ao mesmo tempo, cada uma no seu processo filho, ambas `running`, com progresso e eventos próprios.
2. Dependências entre etapas passam a ser explícitas (grafo), e não a ordem da tupla. Refazer o Áudio não invalida as Imagens, e refazer as Imagens não invalida o Áudio. Montagem e Validação continuam dependentes de ambas.
3. Pausa, retomada, nova tentativa, perda de lease, órfã e falha continuam corretas com duas etapas em execução.
4. O painel mostra as duas etapas correntes.
5. Uma chave de configuração desliga o paralelismo (volta ao comportamento atual).

## Não-objetivos

- Paralelismo entre runs diferentes da fila.
- Paralelizar Áudio com Imagens pelo ComfyUI (as duas usam a GPU; o broker serializaria de qualquer jeito).
- Paralelizar outras etapas (pesquisa, roteiro, plano de mídia, montagem e validação têm dependência de dados em série).
- Pausar uma etapa no meio. A pausa segue aplicada no limite das etapas.
- Mudar a ordem canônica `ETAPAS` (painel, ordenação SQL `_stage_order_sql` e listas seguem nela).

## Anti-objetivos (falha mesmo que funcione)

- Dois consumidores de GPU ao mesmo tempo.
- A run virar `failed`, `paused`, `completed` ou `interrupted` enquanto uma etapa dela ainda roda num processo filho.
- Refazer o Áudio jogar fora imagens prontas (cota gasta à toa), ou o contrário.
- Uma etapa `running` órfã que nenhum caminho reseta (run travada).
- Montagem começar sem as duas etapas `succeeded`.

## Abordagens consideradas

- **A. Processo de adiantamento ao lado da etapa Áudio.** Um filho extra gera as imagens no cache do Codex (`video/images/<beat>.png` + recibo `.codex.json`). Depois a etapa Imagens só reaproveita. Máquina de estados intacta. Contra: o progresso real das imagens fica escondido durante o Áudio.
- **B. Etapas paralelas de verdade (escolhida pelo criador).** O worker executa como grafo de dependências e roda juntas as etapas prontas que não disputam recurso local. Progresso real das duas no painel, e o retry fica independente. Contra: mexe no worker, no control plane, no repositório e no painel.
- **C. Thread dentro do processo do Áudio.** Acopla imagem ao áudio. Se o áudio terminar antes, a thread morre no meio de uma geração e desperdiça cota. Descartada.

## Desenho

### 1. Grafo de dependências no domínio ([domain/operacao.py](../../../src/forge/domain/operacao.py))

```python
DEPENDENCIAS: Mapping[StageName, frozenset[StageName]] = {
    PREPARACAO: {},
    PESQUISA: {PREPARACAO},
    ROTEIRO: {PESQUISA},
    PLANO_MIDIA: {ROTEIRO},
    AUDIO: {PLANO_MIDIA},
    IMAGENS: {PLANO_MIDIA},
    MONTAGEM: {AUDIO, IMAGENS},
    VALIDACAO: {MONTAGEM},
}
```

- `dependentes_de(stage)` passa a ser o fecho transitivo de quem depende de `stage`, mais o próprio `stage`, devolvido na ordem de `ETAPAS` (quem chama continua recebendo uma tupla ordenada). Exemplos: `dependentes_de(AUDIO) == (AUDIO, MONTAGEM, VALIDACAO)`; `dependentes_de(PLANO_MIDIA) == (PLANO_MIDIA, AUDIO, IMAGENS, MONTAGEM, VALIDACAO)`.
- O grafo vale sempre, com ou sem paralelismo ligado e com qualquer provider: é dependência de dados, não de recurso. Com o paralelismo desligado, refazer o Áudio também deixa de invalidar as Imagens.
- Um teste confere que `DEPENDENCIAS` cobre todo `StageName` e respeita a ordem de `ETAPAS` (cada dependência vem antes), para a ordem canônica continuar sendo uma ordenação topológica válida.

### 2. Quem pode rodar junto: recursos locais por etapa

Função pura nova (domínio ou `services/`, decisão do builder):

```python
def recursos_locais(stage: StageName, settings: Settings) -> frozenset[str]
```

- `AUDIO` → `{"tts"}` (GPU no `vulkan`, CPU no `cpu`: os dois são locais).
- `IMAGENS` → `frozenset()` com `image_provider == "codex"`, senão `{"imagem"}`.
- As demais → `{"local"}` (marcador conservador: não entram em paralelo).

Regra: um conjunto de etapas prontas roda junto quando **no máximo uma** delas tem recursos locais. Na prática, hoje: Áudio + Imagens Codex. Com o ComfyUI, as Imagens têm recurso local e o worker as roda em série, como hoje (ordem `ETAPAS`: Áudio primeiro).

Chave `FORGE_ETAPAS_PARALELAS` (`etapas_paralelas: bool = True` em [infrastructure/config.py](../../../src/forge/infrastructure/config.py)). Desligada, o worker escolhe sempre uma etapa por vez, a primeira pronta na ordem `ETAPAS`. O resultado é idêntico ao atual.

A decisão é tomada no pai (worker), lendo `Settings` no momento de iniciar as etapas.

### 3. Etapas prontas ([services/worker.py](../../../src/forge/services/worker.py))

`_primeira_nao_concluida` vira `etapas_prontas(stages) -> list[StageRun]`:

- Se alguma etapa corrente está em `paused`, `pausing`, `failed`, `interrupted` ou `invalidated`: lista vazia (mantém a regra atual de deixar o estado visível em vez de seguir).
- Se alguma está `running`: lista vazia para o laço de início (quem está rodando é tratado pelo caminho de órfã ou pelo próprio worker, ver §5).
- Senão: as `pending` cujas dependências estão todas `succeeded`, na ordem `ETAPAS`.

O worker então filtra pela regra de recursos (§2): com paralelismo, pega o maior prefixo da lista que respeita "no máximo uma com recurso local"; sem paralelismo, só a primeira.

Hoje isso devolve no máximo `[AUDIO, IMAGENS]`.

### 4. Execução de mais de uma etapa no worker

`run_once` continua síncrono do ponto de vista do chamador: só volta quando **todas** as etapas que iniciou terminaram. Dentro dele:

- `_pause_before_stage` roda uma vez antes de iniciar o grupo, como hoje.
- Cada etapa é iniciada por `_start_stage` (sua própria transação, evento `stage.started`, `StageContext` próprio).
- **Um** `LeaseHeartbeat` por run, compartilhado. O `cancel_event` de todos os contextos é o mesmo `ownership_lost`. Perda de lease cancela todos os filhos.
- Cada etapa executa numa thread própria (`concurrent.futures.ThreadPoolExecutor`). A thread só chama `executor.execute(context, emit)`, e o trabalho pesado já está no processo filho. O `EventSink` de cada contexto já abre transação própria por evento. O builder confere que `Database` abre conexão por uso e não compartilha conexão SQLite entre threads.
- Quando **cada** etapa termina, o worker fecha **a etapa** na hora (status, progresso, `gate_status`, evento `stage.succeeded`/`stage.failed`), para o painel não mostrar `running` numa etapa que já acabou. Fechar etapa e mudar a run passam a ser passos separados de `_finish_stage`:
  - `_finalizar_etapa(context, result)`: só a etapa e o evento dela.
  - `_finalizar_run(...)`: depois que **todas** as etapas do grupo fecharam, numa transação: aplica a pausa aceita, a falha ou a validação final, como hoje.
- Falha de uma etapa **não cancela a irmã**. A irmã termina e o trabalho dela fica: TTS pronto ou imagem já paga é reaproveitado na retomada. Depois do grupo, se alguma falhou, a run vai a `failed` com o `failure_code`/`failure_message` da **primeira que falhou** (na ordem de término). As outras falhas ficam no `stage.failed` de cada etapa.
- Pausa aceita durante o grupo: mantém a regra atual de `_finish_stage` para cada etapa. A que termina com a pausa aceita fecha `pausing → paused` (com progresso e `gate_status`), e a retomada a refaz reaproveitando os itens prontos. A run vai a `paused` (e o comando de pausa a `applied`) só quando o grupo inteiro fechou. Uma etapa que terminou **antes** de a pausa ser aceita já fechou `succeeded` e fica assim.
- Perda de lease no meio do grupo: espera as threads voltarem (os filhos recebem cancelamento) e segue o caminho atual `_run_after_ownership_loss`.
- Checkpoints editoriais (`pesquisa`, `plano_midia`) e a conclusão (`validacao`) nunca estão num grupo paralelo. A lógica deles migra para `_finalizar_run` sem mudança de regra.

### 5. Órfãs, lease expirado e retomada

- `_orphan_running_stage` → todas as etapas correntes `running`. `ControlPlaneService.interrupt_orphan_stage(run_id, stage_id)` passa a interromper **todas** as `running` da run (assinatura com lista de ids, ou sem id: decisão do builder), com um `run.interrupted` só.
- `OperacaoRepository.interrupt_expired`: marca `interrupted` **todas** as etapas correntes nos status esperados, não só a primeira.
- `request_resume`: reseta para `pending` **todas** as etapas `paused`/`failed`/`interrupted`, não só a primeira.
- `request_retry_stage`: sem mudança de código além de usar o novo `dependentes_de`. Conferir as regras de `aguardando_editorial` (`PLANO_MIDIA in dependent_stages` etc.), que continuam corretas com o fecho transitivo.

### 6. Broker

`montar_broker`: com `image_provider == "codex"`, `imagem` entra em `sem_gpu`. Hoje a geração dos beats já pula o broker, mas qualquer outro caminho que reivindique `imagem` (thumbnail, futuro) despejaria o TTS residente durante o paralelo. O builder confere `_thumbnail` em [executors/imagens.py](../../../src/forge/executors/imagens.py).

### 7. API e painel

- `RunDetail` ganha `current_stages: list[StageName]` (todas as `running`). `current_stage` continua (primeira `running` na ordem, ou o valor atual), para não quebrar contrato nem testes de contrato.
- [web/components/active-run.tsx](../../../web/components/active-run.tsx): com duas etapas correntes, mostra as duas ("Áudio + Imagens"). O builder confere também `dashboard.tsx` e `history.tsx`, que leem `current_stage`.
- Atualizar `web/lib/api.contract.test.ts` e os testes do componente.

### 8. Testes

- Domínio: `dependentes_de` pelo grafo; `DEPENDENCIAS` completo e topológico; `recursos_locais`; seleção do grupo com e sem paralelismo, com Codex e ComfyUI.
- Worker (executores falsos, sem processo): Áudio e Imagens iniciam juntas e ficam `running` ao mesmo tempo (um executor falso espera um `Event` liberado pelo outro, provando a sobreposição); a que termina primeiro fecha antes da outra; falha de uma deixa a irmã terminar e a run `failed` com a falha da primeira; pausa durante o grupo; perda de lease cancela as duas; órfã com duas `running`; retomada reseta as duas.
- Control plane: retry do Áudio não invalida Imagens e vice-versa; retry do plano invalida as duas.
- Aceite ponta a ponta: variante de `test_run_short_ponta_a_ponta`/aceite longo com `image_provider="codex"` falso, conferindo a sobreposição pelos eventos `stage.started`/`stage.succeeded`.
- Chave desligada: comportamento sequencial idêntico ao atual.

### 9. Documentação

Atualizar o CLAUDE.md (seção do broker/runner ou uma nota nova) com a regra: etapas prontas sem disputa de recurso local rodam juntas, o grafo `DEPENDENCIAS` substitui a ordem como dependência, e existe a chave `FORGE_ETAPAS_PARALELAS`.

### 10. Regras finas (da revisão do builder)

- **Retry com irmã parada.** `request_retry_stage(X)` invalida `dependentes_de(X)`, como no desenho. Além disso, ele reseta para `pending` toda etapa corrente fora desse conjunto que esteja `failed`, `paused` ou `interrupted`. Sem isso, retry do Áudio numa run com Imagens `failed` reenfileira a run e o worker não acha etapa pronta (§3), e a run trava. O evento `stages.invalidated` lista também essas etapas.
- **`interrupt_expired` com várias etapas.** Marca `interrupted` todas as etapas correntes em `running` ou `pausing`. O caso `pending` de `_CURRENT_STAGE_STATUSES` (run em `preparing`) segue marcando só a primeira, como hoje, para não varrer Montagem e Validação ainda não iniciadas.
- **Fechar etapa ≠ fechar run.** `_finalizar_etapa` nunca mexe em lease, status da run nem comando. Ela só lê se há pausa aceita, para decidir `succeeded` ou `paused` na etapa. Quem muda a run, solta o lease e marca o comando de pausa `applied` (uma vez) é `_finalizar_run`, depois de o grupo inteiro fechar. O retorno antecipado por `lease_owner` diferente vale nos dois.
- **Estado misto é válido.** Pausa aceita no meio do grupo pode deixar uma etapa `succeeded` (terminou antes) e a outra `paused`. A retomada reseta todas as `paused`/`failed`/`interrupted` (§5) e segue.
- **Qual falha vai para a run.** A primeira na ordem `ETAPAS` entre as que falharam no grupo, e não a primeira a terminar. A ordem fica determinística.
- **`run_once` não emenda grupos.** Fechado o grupo, volta. A próxima chamada relê as etapas e inicia o que estiver pronto.
- **`current_stage`.** Com etapas `running`, é a primeira delas na ordem `ETAPAS`. Sem nenhuma, mantém o cálculo atual de `studio_query.py`.
- **Catálogo entre etapas irmãs.** Antes de implementar, conferir que `CatalogoArtefatos.reusable_outputs` e `ChildEventProjector` filtram por estágio/`stage_run_id` e não confundem itens e artefatos de Áudio e Imagens gravados ao mesmo tempo. Se algum filtro for só por run, ele passa a filtrar por etapa.
- **Executores falsos nos testes** observam o mesmo `cancel_event` do contexto. Não há caminho de cancelamento extra.

## Decisões minhas (o criador pode corrigir)

- Falha de uma etapa não cancela a irmã, porque o trabalho dela é reaproveitado na retomada.
- Pausa durante o grupo: a regra por etapa continua a de hoje, e a run só pausa quando o grupo fecha.
- Paralelismo ligado por padrão, com chave para desligar.
- O grafo de dependências vale mesmo com o paralelismo desligado (refazer Áudio deixa de apagar imagens em qualquer modo).
- Só Áudio + Imagens Codex ganha paralelo agora. A regra de recursos já cobre outro par futuro sem `if` novo.

## Fica com o builder

- Onde mora `recursos_locais` (domínio puro recebendo os campos necessários, ou `services/`).
- Assinatura nova de `interrupt_orphan_stage`.
- Estrutura das threads no worker, desde que `run_once` só volte com o grupo inteiro fechado.
- Ajuste fino do texto do painel para duas etapas correntes.
