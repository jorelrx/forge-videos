# Modelos pela tela (Produção e Mente) — design

Data: 2026-12-07. Estado: aguardando aprovação do criador.

## Intenção

Hoje o modelo que gera pesquisa e roteiro e o modelo da Mente do canal vêm do
`.env` (`FORGE_PROVIDER`, `FORGE_MODEL`, `FORGE_MENTE_CANAL_PROVIDER`,
`FORGE_MENTE_CANAL_MODEL`). Trocar exige editar o arquivo e, para parte do
Studio, reiniciar: as etapas do pipeline rodam em processo filho e já releem o
`.env`, mas a API guarda as `Settings` em `get_settings()` (`@lru_cache`,
[infrastructure/config.py](../../../src/forge/infrastructure/config.py)), então
Board criativo, Shorts derivados, `verificar_tema` e as sessões da Mente, a tela
Sistema e o worker (agrupamento paralelo, liberador da GPU) continuam no valor
antigo até reiniciar.

O criador quer escolher, pelo painel, **um modelo para a Produção e outro para a
Mente**, e que a troca valha sem editar `.env` e sem reiniciar o Studio.

## Decisões do criador

- Dois seletores independentes: **Produção** e **Mente do canal**.
- O **revisor do roteiro usa o mesmo modelo da Produção**. A opção de revisor em
  outro provider (`FORGE_REVIEW_PROVIDER`/`FORGE_REVIEW_MODEL`) deixa de existir.
- Abordagem **A**: valor gravado no banco do Studio; o worker passa o modelo
  efetivo a cada etapa; a API aplica o valor do banco a cada uso.

## Objetivos

- Tela de configuração com Produção (provider + modelo) e Mente (provider +
  modelo + preço quando necessário).
- Troca vale para a próxima etapa ou sessão que começar, em todos os processos
  (API, worker, filhos), sem reinício.
- Sem linha no banco, vale o `.env` como hoje (instalação nova ou antes da
  primeira escolha não muda de comportamento).

## Não-objetivos

- Troca de modelo por vídeo no formulário "Novo vídeo" (não pedido).
- Modelo por canal: a configuração vale para a instalação inteira.
- Esforço de raciocínio (`FORGE_EFFORT`, `FORGE_CLAUDE_EFFORT`,
  `FORGE_CODEX_EFFORT`) continua no `.env`. `codex_effort` também serve à
  geração de imagem; misturar isso na tela abriria outro assunto.
- Provider de imagem, TTS, ComfyUI: fora.
- CLI (`forge roteiro`, `forge temas`): continua lendo `.env` e `--provider`, sem
  depender do banco do Studio.
- Pesquisa e roteiro com modelos diferentes entre si: a Produção é um modelo só.

## Anti-objetivos (falha mesmo que "funcione")

- Chave de API digitada na tela ou gravada no banco. Chaves ficam no `.env`.
- Uma etapa em andamento trocar de modelo no meio (o grafo do roteiro, por
  exemplo, rodar parte das seções num modelo e parte em outro).
- `FORGE_MODEL` do `.env` vazar para o provider escolhido na tela (ex.: tela diz
  `claude` com modelo padrão e o filho recebe `gpt-6.1-sol` do `.env`).
- Revisor rodando em provider diferente do escritor por resto de configuração.

## Abordagens consideradas

- **A. Tabela no banco + modelo efetivo passado a cada etapa** (escolhida). Segue
  o padrão do Studio (estado no SQLite com migração), registra quem mudou e
  quando, mantém o processo filho sem banco, e o contexto da etapa leva o modelo
  usado de fato. Custo: migração e vários pontos de leitura a trocar.
- **B. Arquivo JSON fora do `.env`** lido por `Settings()` como fonte que vence o
  `.env`. Menos código, mas foge do padrão SQLite, sem autoria, e exige trava de
  arquivo e cache por `mtime`. Rejeitada pelo criador em favor da A.
- **Tela escrevendo no `.env`**: descartada. Mexe no arquivo das chaves e não
  resolve o cache da API.

## Desenho

### Banco (migração v21)

`LATEST_SCHEMA_VERSION` passa a 21, `_upgrade_v20_to_v21` em
[repositories/migrations.py](../../../src/forge/repositories/migrations.py).

Tabela `configuracao_modelos`:

| coluna | tipo | regra |
|---|---|---|
| `escopo` | TEXT PK | `CHECK (escopo IN ('producao','mente'))` |
| `provider` | TEXT NOT NULL | produção: `anthropic`, `openai`, `lm-studio`, `codex`, `claude`; mente: `claude`, `anthropic`, `openai` (validado no código; `CHECK` opcional) |
| `modelo` | TEXT NULL | nulo = padrão do provider |
| `preco_entrada_usd_mtok` | REAL NULL | só `mente`; os dois preços juntos ou nenhum |
| `preco_saida_usd_mtok` | REAL NULL | idem |
| `atualizado_por` | TEXT NOT NULL | `conta_id` de quem salvou |
| `atualizado_em` | TEXT NOT NULL | `instante()` UTC |

Sem linha para um escopo = vale o `.env`. A migração não semeia linhas (ela não
conhece o `.env`); "começa igual ao `.env`" sai do fallback.

Acesso por um repositório novo (`repositories/configuracao_modelos.py`).

### Valor efetivo (uma função só)

Uma função pura de aplicação, por exemplo `aplicar_modelos(settings, linhas) ->
Settings`, e um leitor `settings_efetivas(settings, db) -> Settings` que lê a
tabela e aplica. Regras:

- **Produção**: `provider` = o da linha; `model` = o da linha ou, se nulo,
  `MODELO_PADRAO[provider]` **resolvido explicitamente** (nunca deixar `model`
  herdado do `.env` quando o provider veio da tela).
- **Mente**: `mente_canal_provider`, `mente_canal_model` (ou o padrão de
  `resolved_mente_canal_model`), e os preços da linha substituem
  `FORGE_MENTE_CANAL_PRECO_*` quando presentes.
- Os validadores de `Settings` continuam valendo: aplicar por
  `Settings.model_validate({...settings.model_dump(), ...})` ou equivalente, não
  `model_copy` sem validação.
- Leitura do banco é barata (uma linha por escopo); não há cache. Falha de leitura
  (`sqlite3.Error`) cai para o `.env` com o log `configuracao_modelos_ilegivel`,
  nunca derruba etapa ou sessão.
- **Fallback sem reinício** (decisão minha): sem linha no banco, os campos de
  modelo (`provider`, `model`, `mente_canal_provider`, `mente_canal_model`,
  preços da Mente) vêm de um `Settings()` novo, lido na hora, não do objeto em
  cache de `get_settings()`. Assim "Voltar ao `.env`", ou uma edição do `.env`,
  vale na API e no worker sem reiniciar, igual ao processo filho. Os demais
  campos seguem do objeto em cache.

### Revisor = escritor

- Remover `review_provider` e `review_model` de `Settings`, `build_review_model`
  ([llms/model.py](../../../src/forge/llms/model.py)), o parâmetro `revisor=` de
  `build_graph` ([orchestration/graph.py](../../../src/forge/orchestration/graph.py))
  e seus usos em [executors/roteiro.py](../../../src/forge/executors/roteiro.py),
  [cli.py](../../../src/forge/cli.py), [services/saude.py](../../../src/forge/services/saude.py),
  [services/preflight.py](../../../src/forge/services/preflight.py) e
  `/api/system/config/effective`. `Settings` tem `extra="ignore"`, então um
  `FORGE_REVIEW_*` antigo no `.env` passa a ser ignorado sem erro.
- O nó `review` usa o mesmo modelo do escritor. O campo `revisor_provider` no
  progresso do grafo passa a ser sempre o provider da Produção (ou sai).
- Atualizar a seção Providers do `CLAUDE.md`.

### Produção: do banco ao processo filho

- `StageProcessExecutor._snapshot` ([executors/process.py](../../../src/forge/executors/process.py))
  já tem `context.db`. Ele lê o valor efetivo e grava em `RunSnapshot` um campo
  novo opcional, por exemplo `modelo_producao: {provider, modelo}` com o modelo
  sempre resolvido (nunca nulo). Campo opcional com padrão `None`, para contextos
  antigos e testes seguirem válidos.
- No filho, [executors/entrypoint.py](../../../src/forge/executors/entrypoint.py)
  aplica esse valor **antes** de construir o executor, de forma que todo
  `Settings()` criado no filho (os executores criam o próprio em
  `settings or Settings()`) veja o provider e o modelo da tela. Sugestão: definir
  `FORGE_PROVIDER` e `FORGE_MODEL` em `os.environ` do filho (variável de ambiente
  vence o `.env` no pydantic-settings). Alternativa equivalente: passar pelo
  `env` do `SubprocessExecutor`. Escolha do construtor, desde que vale para todo
  `Settings()` do filho.
- O registrador de chamadas já grava `modelo` e `provider` por chamada; com a
  aplicação antes, ele registra o efetivo.
- A etapa lê o valor **ao ser lançada**. Mudar na tela durante uma etapa não a
  afeta; refazer a etapa depois usa o modelo novo.

### Produção: pontos que leem o provider fora do filho

Todos passam a usar `settings_efetivas` no momento do uso:

- [gpu/liberadores.py](../../../src/forge/gpu/liberadores.py) (`settings.provider != "lm-studio"`)
  e `montar_broker` (`sem_gpu`), onde rodarem fora do filho.
- API: [services/board_criativo.py](../../../src/forge/services/board_criativo.py),
  [services/shorts.py](../../../src/forge/services/shorts.py),
  [services/mente_canal_plano.py](../../../src/forge/services/mente_canal_plano.py)
  (juiz de `verificar_tema`), [services/saude.py](../../../src/forge/services/saude.py)
  e [services/preflight.py](../../../src/forge/services/preflight.py),
  `/api/system/config/effective`.
Fora de escopo, conferido no código: o agrupamento paralelo do worker
(`recursos_locais` em [domain/paralelismo.py](../../../src/forge/domain/paralelismo.py))
não lê o provider do LLM, as etapas de LLM são uma cadeia em `DEPENDENCIAS` e
`stage_timeout` não depende do provider. Nada muda ali.

O construtor deve procurar outros leitores de `settings.provider`,
`resolved_model` e `resolved_api_key` fora da CLI e tratá-los igual.

### Mente

- **Sessão presa ao modelo do preparo** (decisão minha). Hoje o preparo
  (`preparar_ciclo`, `preparar_pedido_video`, `preparar_conversa`, dentro da
  requisição ou do agendador) grava só `modelo` em `mente_canal_sessoes`, e
  `_executar` roda depois numa thread e monta modelo e `Orcamento` com as
  settings daquele momento. Passa a ser: o preparo lê o valor efetivo e grava na
  sessão `provider`, `modelo` e os dois preços (colunas novas em
  `mente_canal_sessoes`, na mesma migração v21; sessões antigas ficam com nulo e
  caem no valor efetivo); `_executar` reconstrói o modelo e o `Orcamento` **a
  partir da linha da sessão**, nunca da tabela atual. Custo e chamada nunca ficam
  em modelos diferentes.
- **Conversa reaberta mantém o modelo dela** (decisão minha): `reabrir_conversa`
  continua com o provider, modelo e preços gravados na sessão, para o histórico
  não atravessar providers. Conversa nova usa o modelo atual. A tela avisa:
  "Conversas já abertas seguem com o modelo em que começaram."
- `GET /api/canais/{canal}/mente` (`_modelo`) mostra o efetivo.

### API

Rotas novas, sob conta logada (`conta_atual`; não há papel de administrador no
Studio, então qualquer conta logada pode mudar):

- `GET /api/configuracao/modelos` → por escopo: `provider`, `modelo` (resolvido),
  `modelo_salvo` (nulo = padrão), `origem` (`tela` ou `env`), `atualizado_por_nome`,
  `atualizado_em`, preços (mente) e `preco_da_tabela` (mente); e `opcoes`:
  providers permitidos por escopo, sugestões de modelo por provider
  (`MODELO_PADRAO`, `PRECOS_USD_POR_MTOK` para claude/anthropic, e, para
  `lm-studio`, os modelos que o LM Studio lista, em melhor esforço com prazo
  curto) e `chave_presente` por provider (booleano; nunca o valor).
- `PUT /api/configuracao/modelos/{escopo}` com `{provider, modelo|null,
  preco_entrada_usd_mtok?, preco_saida_usd_mtok?}`. Recusas:
  - 422 de validação: provider fora do escopo, modelo vazio ou acima de 200
    caracteres, um preço sem o outro, preço negativo, preço em `producao`.
  - 409 `chave_ausente`: provider que exige chave (`anthropic`, `openai`) sem a
    chave no `.env`, com mensagem dizendo qual variável definir.
  - 409 `modelo_obrigatorio`: mente com `openai` sem modelo.
  - 409 `preco_obrigatorio`: mente com modelo fora de `PRECOS_USD_POR_MTOK` e sem
    os dois preços (a mesma regra do preparo da sessão, antecipada para a hora de
    salvar).
- `DELETE /api/configuracao/modelos/{escopo}` → apaga a linha, volta ao `.env`.
- Toda gravação loga `configuracao_modelo_alterada` (escopo, provider, modelo,
  conta). Não vira marco da linha do tempo (é da instalação, não de um canal).

### Painel

Página nova de configuração da instalação (rota sugerida `/configuracoes`),
alcançável de qualquer página de canal (link na barra lateral ou no cabeçalho;
lugar exato é do construtor):

```
Configurações › Modelos
┌ Produção (pesquisa, roteiro, revisão, embalagem) ┐
│ Provider  [codex ▾]                              │
│ Modelo    [gpt-6.1-sol      ] (sugestões)        │
│ Origem: tela · alterado por Fulano, 07/12 14:02  │
├ Mente do canal ──────────────────────────────────┤
│ Provider  [claude ▾]                             │
│ Modelo    [claude-sonnet-5-5]                    │
│ Preço     US$ 2 / 10 por MTok (tabela)           │
└──────── [Salvar]  [Voltar ao .env] ──────────────┘
```

- Modelo é campo de texto com sugestões (`datalist`), aceita digitar.
- Provider sem chave aparece com aviso ("defina `FORGE_OPENAI_API_KEY` no
  `.env`") e salvar mostra o erro da API.
- Mente com modelo fora da tabela mostra os campos de preço, obrigatórios.
- Texto curto: "Vale a partir da próxima etapa ou sessão. O que está rodando
  termina com o modelo atual."
- Mensagem de sucesso em região `role=status`; erros com o código HTTP legível,
  como nas outras telas.

### Testes

- Migração v20→v21.
- `aplicar_modelos`: sem linha = `.env`; provider da tela com modelo nulo não
  herda `FORGE_MODEL`; preços da mente; validadores mantidos.
- `StageProcessExecutor._snapshot` grava `modelo_producao`; entrypoint faz todo
  `Settings()` do filho ver o valor (teste com executor falso que cria `Settings()`).
- Fallback: sem linha, editar o `.env` muda o efetivo na API sem reiniciar.
- Rotas: GET/PUT/DELETE, as recusas, `chave_presente` sem vazar chave.
- Mente: preparo grava provider, modelo e preços; mudar a tabela entre preparo e
  execução não muda modelo nem preço da sessão; conversa reaberta mantém o dela.
- Revisor: grafo sem `revisor=`; roteiro com review no mesmo modelo; a chave
  `revisor` sai do `input_hash` do roteiro.
- Painel: componente da página (vitest), incluindo campos de preço e aviso de chave.

## Deixado ao construtor

- Mecanismo exato de aplicar no filho (env do processo ou `os.environ` no
  entrypoint), desde que cubra todo `Settings()` do filho.
- Nome e lugar do link para a página de configuração.
- Forma de listar modelos do LM Studio (endpoint e prazo), sempre em melhor
  esforço.
- Nome do campo novo em `RunSnapshot` e do repositório.
- `chave_presente` segue as buscas de chave que já existem: `FORGE_API_KEY`
  genérica conta para a Produção e não para a Mente.
