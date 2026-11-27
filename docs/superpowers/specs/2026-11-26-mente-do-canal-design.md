# Forge Video Studio · Mente do canal

**Design para revisão · 26 de novembro de 2026**

## Intenção

Gerenciar o Conquistas Cósmicas hoje exige juntar peças espalhadas: ver os insights numa tela, criar vídeos e Shorts em outra, e ligar uma coisa à outra de cabeça — o que deu errado, por quê, o que mudar no próximo vídeo. A Mente é um agente que faz essa ligação. Ela estuda o próprio canal e canais de referência, planeja, gera e publica vídeos, acompanha o resultado e aprende, tudo com rastro completo numa página do Studio.

Sucesso: o criador entra no Studio e em poucos minutos sabe como o canal está, o que a Mente fez, o que espera dele e por quê — sem montar isso sozinho. O critério de valor dos experimentos é o resultado medido (o que performa mais vence), dentro dos limites abaixo.

## Objetivos

- Um agente por canal que roda em ciclos agendados e sob demanda, e conversa com o criador.
- Estudar canais de referência (lista do criador + descobertos), guardando tudo o que for estudado.
- Ler os resultados do próprio canal e tirar lições com nível de confiança explícito.
- Criar fluxos de geração como experimentos, medir e propor promoção.
- Planejar calendário de longos e Shorts, gerar e publicar segundo regras de aprovação por fluxo.
- Registrar toda interação: pergunta, resposta, passos seguidos (cada ferramenta chamada), custo.
- Página **Mente** no Studio com abas.

## Não-objetivos

- Mudar a voz do canal. `skills/canal.md` não é tocado pela Mente, e a voz não é variável de experimento.
- Integrar vidIQ nestas fases. Fica como fonte opcional futura (MCP oficial, `https://mcp.vidiq.com/mcp`, API key só leitura, créditos mensais) se o núcleo mostrar falta de volume de palavra-chave e tendências.
- Orquestrador externo (n8n, rotinas na nuvem). Tudo roda no forge.
- Multi-canal além do que o Studio já faz: uma Mente por canal vinculado.

## Anti-objetivos (falha mesmo que funcione)

- Vídeo publicado sem o criador ver, vindo de fluxo que ele nunca aprovou.
- Fato sem fonte do acervo, ou título/thumbnail que promete o que o vídeo não tem (política de práticas enganosas do YouTube — strike derruba o canal).
- Custo de API descontrolado: um ciclo que roda sem teto.
- Log que não permite reconstruir por que a Mente fez algo.
- Lição apresentada com mais certeza do que a amostra permite (o canal tem poucos vídeos).

## Abordagens consideradas

| Abordagem | Troca | Decisão |
|---|---|---|
| **A. Ciclos em código, modelo só nos julgamentos** | Previsível, barato, testável; comportamento novo exige código. | Não escolhida. |
| **B. Agente livre com ferramentas** | Decide a ordem dos passos sozinho, acha caminhos não programados, chat pode agir; custo e duração variáveis, log é sequência de chamadas. | **Escolhida pelo criador.** |
| Orquestrador externo | Página e log fora do Studio. | Descartada. |

Motor do agente B:

| Motor | Troca | Decisão |
|---|---|---|
| Forge como servidor MCP + `claude -p`/`codex exec` (assinatura) | Custo ~zero; loop dentro da CLI, controle menor. | Não escolhido. |
| **Loop próprio em LangGraph no forge, API paga** | Controle total de cada passo, orçamento exato, testes com modelo falso; paga por token. | **Escolhido pelo criador.** |

Depois da Fase 1 o criador pediu a assinatura: o loop continua próprio, e só o modelo passa a ser chamado pelo `claude -p` (ver **O agente**).

## Decisões do criador

1. **Gerente com aprovação**, refinado em regra por fluxo:
   - **Fluxo novo (experimental):** a Mente cria e gera o vídeo, **não publica**. O vídeo pronto entra na fila de decisões; aprovado, ela agenda; recusado, ela guarda o motivo.
   - **Fluxo aprovado:** a Mente faz tudo sozinha — tema, geração, agendamento.
   - Só fluxos **testados e aprovados pelo criador** publicam sem aprovação.
2. **Resultado decide** entre tática viral e identidade, **exceto a voz**, que é fixa.
3. Canais de referência: **o criador passa uma lista e a Mente descobre mais**.
4. Guardar tudo do que foi estudado: canal, vídeo, link e o que mais for obtido; mostrar o que foi estudado e o resultado.
5. Página: **painel com abas** (Visão geral, Decisões, Calendário, Experimentos, Estudos, Log) + painel lateral "Perguntar à Mente".
6. Agente livre com ferramentas, loop próprio em LangGraph, API paga.
7. **A Mente usa o Board Criativo, não o substitui.** O Board ("Próximo vídeo") continua como está, com seu chat por episódio; a Mente tem o chat do canal inteiro. A Mente lê o estado do Board (posicionamento, ideias salvas, pautas e aprovações) e, na Fase 4, gera vídeo criando a pauta pelo caminho de aprovação do Board, para que toda run nascida da Mente tenha pauta visível lá. Fundir os dois fica para depois de usar.

## Regras invioláveis (aplicadas pelas ferramentas, nunca pelo prompt)

O agente pode tentar qualquer coisa; o servidor recusa o que viola regra, e a recusa volta ao agente como resultado da ferramenta e entra no log.

- `agendar_publicacao` recusa run cujo fluxo (id **e** versão) não esteja `aprovado`, salvo se houver aprovação do criador para aquele vídeo.
- Nenhuma ferramenta altera instruções de fluxo existente. Mudar = nova versão, que nasce `experimental`.
- Nenhuma ferramenta promove fluxo. Promoção e rebaixamento são ações do criador na página.
- Nenhuma ferramenta escreve em `skills/` ou `prompts/`.
- Publicação é sempre **agendada** com antecedência mínima (proposta: 12 h, configurável), privada até a data — janela para o criador cancelar. Nunca `public` imediato.
- Limite semanal de vídeos gerados e publicados, definido pelo criador.
- Run que reprova em qualquer gate (roteiro, embalagem, validação final) não é publicada automaticamente: vai para a fila de decisões.
- **Pausar mente** interrompe o ciclo em andamento no próximo passo e impede novos ciclos e conversas com ferramentas de escrita, até retomar.
- Orçamento por ciclo e por dia (chamadas de ferramenta, tokens, custo estimado em US$, cota do YouTube). Estourou: o ciclo termina com estado `orcamento_esgotado` e o log diz em que passo.

A voz e os fatos já têm guarda no pipeline: o revisor carrega `canal.md`, e citações exigem passagem do acervo. A Mente não ganha caminho que contorne esses gates.

## Fluxos: estados e versões

Hoje `fluxos_geracao` guarda `id, nome, descricao, instrucoes, canal_id`, e a run copia o fluxo inteiro para `config_snapshot["fluxo_geracao"]`. A Mente precisa de:

- **Versão**: fluxo identificado por `(id, versao)` ou por hash das instruções; o snapshot da run grava a versão usada, para o placar e para a regra de publicação.
- **Estado por versão**: `experimental` → `aprovado` ↔ `rebaixado`. Só o criador muda para `aprovado`/`rebaixado`.
- **Os fluxos embutidos** (Padrão, Comentários, Gancho inicial) começam `experimental`; o criador marca à mão os que já confia.
- **Origem**: criado pelo criador ou pela Mente, com o raciocínio e as lições que o motivaram.
- **Placar**: vídeos feitos com a versão e resultado comparado à mediana do canal (views D+7/D+28, percentual assistido quando houver), com tamanho da amostra.

A Mente propõe promoção ("promover fluxo X: 3 vídeos, 1,6× a mediana") como item da fila de decisões.

## O agente

- **Loop**: LangGraph, modelo com chamada de ferramentas (`bind_tools`). A Mente usa provider próprio: `FORGE_MENTE_CANAL_PROVIDER` (`claude` | `anthropic` | `openai`), `FORGE_MENTE_CANAL_MODEL`. **Atualização pós-Fase 1, decisão do criador:** o padrão é `claude`, a assinatura pelo mesmo `claude -p` do roteiro. O CLI continua sem ferramentas próprias (`--tools=`); as ferramentas da Mente vão no prompt e o modelo responde por `--json-schema` com `texto` + `chamadas`, que o adaptador converte em `tool_calls` — o laço LangGraph segue sendo o do forge. Nesse provider o custo em US$ é referência (tabela de preços da API) e o limite real é a cota da assinatura. `anthropic`/`openai` seguem disponíveis por chave. Modelo padrão `claude-sonnet-5-5`. Não usa GPU: não passa pelo broker.
- **Gatilhos**: ciclo diário (proposta 06:00, America/Sao_Paulo), ciclo semanal mais profundo (proposta: domingo), ciclo sob demanda pelo botão, e conversa. Cada um tem um objetivo-semente no prompt (diário: ler novidades e resultados; semanal: estudo de referências, revisão de lições, plano da semana).
- **Conversa**: mesmo agente e mesmas ferramentas, com as mesmas regras. O criador pode pedir ação no chat ("gera um short sobre X"); o que ela fizer segue a regra do fluxo.
- **Memória entre ciclos**: o agente não guarda contexto entre execuções. Lembra por dados: lições, estudos, decisões e motivos de recusa do criador, notas que ela grava. O início de cada ciclo carrega um resumo desse estado (as recusas recentes entram sempre, para ela não repetir sugestão recusada).
- **Uma Mente por canal**, no contexto de canal que o Studio já usa (sessão + vínculo). *Minha escolha:* a Mente é compartilhada por quem tem acesso ao canal (mesmo log, notas, pausa, decisões). Quem a **ativa** vira o dono; os ciclos agendados usam a credencial do dono em `acesso_canais` (conta, canal). Credencial sem `yt-analytics.readonly` ou expirada: o ciclo termina `falhou` com código `reconectar` e a Visão geral mostra a ação. Qualquer conta com acesso pode aprovar decisões; o log registra qual conta decidiu.
- **Começa desligada.** *Minha escolha:* nenhum canal gasta API até o criador ativar a Mente. Ciclo perdido (máquina desligada no horário) roda uma vez na subida se ainda for o mesmo dia; dias inteiros perdidos não são recuperados.
- **Raciocínio no log** = o texto visível que o modelo escreve entre chamadas de ferramenta. *Minha escolha:* sem extended thinking — mantém custo menor e os dois providers simétricos.
- **Confiança limitada por código.** *Minha escolha:* relatório e lições são saídas estruturadas por ferramenta (`emitir_relatorio`, `registrar_licao`), e o servidor rebaixa a confiança pela amostra: menos de 3 vídeos = `baixa`; 3 a 5 = no máximo `média`; `alta` só com 6 ou mais. A resposta livre do chat não é limitada, mas não grava lição.

## Log

Toda execução da Mente é uma **sessão** (`ciclo_diario`, `ciclo_semanal`, `ciclo_manual`, `conversa`) com:

- início, fim, estado (`em_andamento`, `concluida`, `falhou`, `pausada`, `orcamento_esgotado`), modelo, tokens, custo estimado;
- mensagens: pergunta do criador, respostas e texto de raciocínio do modelo, em ordem;
- **passos**: cada chamada de ferramenta com nome, entrada, saída (íntegra ou referência a artefato quando grande, como transcrição), duração, custo/cota consumidos, erro ou recusa de regra;
- o que gerou: decisões criadas, runs enfileiradas, publicações agendadas, lições, fluxos, estudos.

Decisões do criador (aprovar, recusar com motivo, promover, rebaixar, pausar) também entram no log. O log é gravado pelo servidor a cada passo, não depende do modelo, e sobrevive a queda no meio do ciclo (sessão órfã vira `falhou` na subida, como os lotes de Shorts).

## Estudos de referência

**Canais**: lista do criador + descobertos (estado `sugerido`, separado da lista). Descoberta, em ordem de custo: canais em destaque dos canais estudados (~1 unidade de cota) e busca por tema (100 unidades, teto diário configurável).

**Por canal**: nome, ID, link, inscritos, total de vídeos, frequência de postagem, mediana de views.

**Por vídeo**: título, link, data, duração, formato (longo/Short), views, likes, comentários, tags, descrição, categoria, **thumbnail baixada**, **transcrição** (`youtube-transcript-api`, MIT; funciona de IP residencial; zona cinza dos termos do YouTube — registrar falha como "sem transcrição", nunca derrubar o ciclo), **retratos** de estatística ao longo do tempo (refeitos enquanto o vídeo tiver menos de 30 dias), **pontuação de outlier** (views ÷ mediana do canal, ajustada por idade).

**Análise da Mente** por vídeo estudado: abertura, estrutura, padrão de título, elementos da thumbnail, por que acha que funcionou.

**Lições**: regra + confiança (`baixa`/`média`/`alta`, com tamanho da amostra) + vídeos de origem + onde foi aplicada e o que aconteceu. A lição é a ponte "estudei → apliquei → deu ou não deu".

Dados de outros canais vêm da YouTube Data API v3 (já configurada; `videos.list` e playlist de uploads custam ~1 unidade por 50 vídeos). Retenção de vídeo alheio não existe em fonte nenhuma; a página não finge ter.

## Página Mente

Rota no contexto do canal (`/canais/[canal]/mente`), item novo na barra lateral. Abas:

- **Visão geral**: o que precisa do criador; canal em 28 dias; próximos 7 dias; placar dos experimentos; últimas lições; estado da Mente (ativa, pausada, próximo ciclo, uso da semana vs limite, custo do dia) e **Pausar mente**.
- **Decisões**: fila de aprovação. Vídeo de fluxo novo com player e aprovar/recusar (recusa pede motivo); propostas de promoção com números.
- **Calendário**: próximos longos e Shorts, fluxo de cada um (aprovado/experimental), horário; cancelar agendamento.
- **Experimentos**: fluxos por versão e estado, vídeos feitos, resultado vs mediana, promover/rebaixar.
- **Estudos**: vistas canais / vídeos / lições; filtro por canal, formato, outlier, com lição, período; detalhe do vídeo com todos os dados acima, curva, análise, lição, onde aplicada, transcrição.
- **Log**: sessões filtráveis (ciclos, conversas, decisões do criador, erros) e busca; detalhe com pergunta, resposta, passos, modelo, tokens, custo, o que gerou.
- **Perguntar à Mente**: painel lateral em qualquer aba; cada conversa vira sessão no Log.

Abas aparecem conforme as fases entregam.

## Fases

Quatro entregas, cada uma útil sozinha. **Cada fase passa por plano próprio**; este documento detalha a Fase 1 e fixa os contratos das demais.

### Fase 1 — Base: agente, log, página

- Loop LangGraph com ferramentas, provider da Mente, orçamento, pausa.
- Tabelas de sessões, mensagens e passos; migração no padrão de `repositories/migrations.py`.
- Ferramentas **só de leitura** sobre o que o forge já tem: resumo e lista de vídeos do canal e detalhe de vídeo (`insights_canal`), desempenho manual, runs e seus estados, publicações agendadas, fluxos, **estado do Board** (posicionamento, ideias salvas, pautas e aprovações). Mais `gravar_nota` (memória da Mente).
- Ciclo diário e sob demanda produzindo um **relatório**: como o canal está, o que funcionou e falhou, com evidência e confiança.
- Página: Visão geral (parcial: canal, relatório, estado, pausar), Log, Perguntar à Mente.
- Aceite: ciclo com modelo falso roteirizado chama ferramentas, grava cada passo, respeita orçamento e pausa; conversa grava pergunta, resposta e passos; sessão órfã vira `falhou`; página mostra o log.

### Fase 2 — Estudos (entregue)

Entregue; ver o plano [2026-11-26-mente-fase2-estudos.md](../plans/2026-11-26-mente-fase2-estudos.md) e a seção "Mente do canal, Fase 2: Estudos" do CLAUDE.md.

Canais de referência (lista + descoberta), coleta, retratos, outliers, transcrição, thumbnail, análise, lições, aba Estudos. Ferramentas novas: `estudar_canal`, `buscar_canais`, `estudar_video`, `registrar_licao`.

### Fase 3 — Experimentos (entregue)

Entregue; ver o plano [2026-11-27-mente-fase3-experimentos.md](../plans/2026-11-27-mente-fase3-experimentos.md) e a seção "Mente do canal, Fase 3: Experimentos" do CLAUDE.md.

Versão e estado de fluxo, placar, `criar_fluxo` (nasce experimental), promoção/rebaixamento pelo criador, aba Experimentos.

### Fase 4 — Plano e execução (entregue)

Entregue; ver o plano [2026-11-27-mente-fase4-plano-execucao.md](../plans/2026-11-27-mente-fase4-plano-execucao.md) e a seção "Mente do canal, Fase 4: Plano e execução" do CLAUDE.md.

Calendário, `gerar_video` (monta a pauta no Board e a aprova pelo caminho de `aprovar_pauta`, que enfileira via `ControlPlaneService.enfileirar` na mesma transação, com `fluxo_geracao` versionado no snapshot e sem revisão editorial; a aprovação registra que foi a Mente), `gerar_shorts_derivados` (caminho de lotes existente), `agendar_publicacao` (via `Publicador`, com as regras), fila de decisões, limite semanal, abas Decisões e Calendário. Short derivado segue a regra de ordem já existente (só depois do `video_id` do longo).

## Restrições do projeto

- Português nos nomes de domínio e logs; `structlog` com campos `key=value`.
- Testes com modelo falso e sem rede; o teste de integração só com credencial real.
- Studio: toda rota sob sessão e vínculo de canal; escrita exige origem do Studio (middleware em `api/app.py`).
- GPU: a Mente não ocupa VRAM; a geração que ela dispara passa pela fila e pelo broker como qualquer run.
- Chave da Mente não cruza providers (mesma regra de `resolved_api_key`).

## Deixado ao construtor

- Esquema exato das tabelas e nomes de colunas.
- Onde o agendador dos ciclos roda (processo próprio `forge mente`, thread da API ou do worker), desde que sobreviva a reinício e não duplique ciclo.
- Formato de streaming da conversa para o painel (SSE já existe em `api/sse.py`).
- Truncamento de saídas grandes no log, desde que a íntegra fique recuperável.
- Valores padrão de orçamento e limite semanal (configuráveis).
- Fórmula exata de outlier ajustado por idade.
