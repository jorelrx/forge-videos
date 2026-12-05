# Página da Mente: encontrar e entender

Data: 2026-12-05. Branch: `feat/analytics-insights` (worktree `analytics-insights`).

## Intenção

O criador acha as informações da página da Mente (`/canais/{canal}/mente`) difíceis de encontrar e de entender. Ele quer uma página que mostre primeiro o que pede ação, explique em linguagem dele o que a Mente concluiu e, em especial, **mostre a lógica que levou a Mente a escolher o tema e a tese de cada vídeo**.

Diagnóstico da tela atual (capturas de 05/12/2026):

- Visão geral: "Precisa de você" ocupa uma caixa grande mesmo vazia; o relatório é um bloco corrido; os achados citam nomes de ferramenta (`resumo_canal`, `listar_videos`) e ids crus (`run 45d065f5`, `XS4pdO4hBlc`); as recomendações são texto sem ação; o placar fica espremido na coluna lateral.
- Experimentos: cada fluxo lista até 17 UUIDs de execução, sem o título do vídeo.
- Seis abas, com a mesma informação em mais de um lugar (placar na Visão geral, em Experimentos e na página Fluxos; Decisões e Calendário falam dos mesmos vídeos).
- Quatro botões de peso parecido no cabeçalho; a conversa fica atrás de um botão e longe dos achados.
- O porquê de cada vídeo existe no banco, mas nenhuma tela o mostra: a `justificativa` de `gerar_video` só vive em `mente_canal_passos.entrada_json` (não entra na pauta nem no snapshot), e a verificação do acervo e a busca de demanda só no Log, como JSON.

## Objetivos

1. **Achar**: o que pede ação do criador fica no topo e só aparece quando existe; menos abas; nada duplicado entre abas.
2. **Entender**: resumo curto antes de evidência; evidência sob demanda; nenhum id cru nem nome de ferramenta visível quando dá para mostrar o título; números com o contexto (contra a mediana, com `n`).
3. **Por que este vídeo**: para cada vídeo gerado pela Mente, uma vista "Da ideia à tese" que encadeia os sinais lidos, a escolha do tema, a verificação no acervo, a pauta (promessa) e a tese que o plano escreveu.

## Não objetivos

- Painel personalizável (fixar e reordenar blocos): foi o caminho C, recusado.
- Mudar o que a Mente decide ou os limites dela. Só muda como ela escreve o relatório (prompt) e o que ela grava como rastro já existente.
- Explicar vídeos do criador (sem a marca `mente_canal`): ficam sem "Por que este vídeo".
- Mexer nas páginas Fluxos, Vídeos e insights ou Linha do tempo, salvo o link de entrada descrito abaixo.

## Anti-objetivos (falha mesmo funcionando)

- Esconder o que exige decisão do criador atrás de um clique a mais do que hoje.
- Inventar explicação: a vista "Da ideia à tese" mostra só o que está gravado (passos, pauta, artefatos da run). Onde falta dado, diz que falta, nunca resume por modelo.
- Quebrar os links que já apontam para a página (`?aba=decisoes|calendario|experimentos|estudos|log`, `?sessao=`), usados pela Linha do tempo.

## Restrições

- Next.js 16 / React 19 / TypeScript do painel, componentes e tokens existentes (`web/app/globals.css`, `@/components/graficos`). Sem biblioteca nova.
- Backend FastAPI + SQLite: nenhuma migração. Tudo o que a vista do porquê precisa já está gravado.
- Acessibilidade no padrão do painel: abas com `role=tablist` e setas, foco ao abrir e fechar painéis laterais, Esc fecha, regiões `aria-live` para estados.
- Texto da Mente é dado: segue renderizado por `TextoMente` (React, nunca HTML).
- Telas largas e estreitas: a coluna lateral desce abaixo do conteúdo em largura pequena.

## Abordagens

- **A. Polimento visual só**: mesmas seis abas, melhor tipografia, ids escondidos, listas recolhidas. Barato, mas a informação continua espalhada; não resolve "difícil de encontrar".
- **B. Reorganizar em torno de "Hoje"** (escolhida pelo criador): cabeçalho de estado compacto, topo com o que pede ação, relatório em camadas, recomendações com ação, ids viram títulos com link, menos abas, conversa em painel lateral, e a vista "Da ideia à tese".
- **C. B mais painel personalizável**: blocos fixáveis e reordenáveis. Bem maior e exige montar a tela antes de ela servir.

## Desenho

### Estrutura da página

Abas novas (ordem fixa): **Hoje**, **Decisões e agenda**, **Experimentos**, **Estudos**, **Histórico**.

- `?aba=` antigo continua valendo: `visao` → Hoje, `decisoes` e `calendario` → Decisões e agenda (com `calendario` rolando até a agenda), `log` → Histórico (com `?sessao=`). Ids novos: `hoje`, `decisoes`, `experimentos`, `estudos`, `historico`.
- Cabeçalho: título, linha de estado e as ações. **Uma** ação primária, "Perguntar à Mente" (abre o painel de conversa); "Pedir vídeo", "Rodar ciclo agora" e "Pausar/Retomar" viram botões secundários, com "Rodar ciclo" e "Pausar" num menu "Mais" em largura pequena.
- **Linha de estado** (abaixo do título, uma linha, quebra em largura pequena): selo Ativa/Pausada/Desligada · próximo ciclo · custo de hoje como medidor (`US$ 0,94 de 5,00`) · vídeo do dia (`1 de 1`) · longos na semana · Shorts na semana · publicações nos próximos 7 dias. Substitui os painéis "Uso da semana" e o cartão de estado da coluna lateral. Modelo do provider vai para a dica (title) do selo.

### Aba Hoje

De cima para baixo:

1. **Precisa de você** — só aparece com algo pendente. Lista curta (até 3) das decisões pendentes com o título do vídeo, tipo em palavras ("Vídeo pronto para publicar", "Promoção de fluxo", "Execução reprovada") e os botões da própria decisão (Aprovar, Recusar com motivo, Dispensar), mais "Ver todas" se houver mais. Avisos de conexão do dono (já existentes) também entram aqui. Sem pendência: nada, nem caixa vazia.
2. **Vídeo de hoje** — o último vídeo longo gerado pela Mente no dia local (ou o mais recente dos últimos 7 dias, com a data): título de trabalho, fluxo com estado, situação da execução (na fila, produzindo, pronta, falhou) com link "Abrir execução", e o botão **"Por que este vídeo"** que abre a vista "Da ideia à tese". Sem vídeo nos 7 dias: o bloco some.
3. **Último relatório**, em camadas:
   - Data e tipo da sessão; o `resumo` em até 3 linhas com "Ler tudo" para expandir.
   - **Achados** como lista compacta: título, selo de confiança, `n` (amostra) e os vídeos citados (`achado.videos`) como títulos com link. A evidência fica recolhida ("Ver evidência"). Os três primeiros visíveis, por confiança (alta, média, baixa) e depois pela ordem do modelo; "Ver os N achados" mostra o resto.
   - **Próximos passos** (as `recomendacoes`): cada uma com as referências que contém resolvidas em ações (ver "Referências no texto"). Uma recomendação sem referência fica como texto.
   - "Como a Mente chegou a isto" abre a sessão no Histórico (já existe).
4. **Próximos 7 dias** — publicações agendadas, como hoje, com título e data; vazio vira uma linha só.
5. **Placar resumido** — por fluxo atual, a razão D+7 contra a mediana do canal em barra horizontal (`GraficoBarrasOrdenadas`) com `n` e confiança, longo e Short separados; link "Ver em Experimentos". Sai da coluna lateral para largura cheia.

### Referências no texto

O texto da Mente (resumo, evidência, recomendações, justificativa) cita execuções por UUID inteiro ou prefixo de 8 hex e vídeos por id de 11 caracteres.

- Rota nova `GET /api/canais/{canal}/mente/referencias?ids=...` (até 50 ids, sob `exigir_canal`): para cada id devolve `{tipo: "run"|"video", id_completo, titulo, href}` quando o id casa com **uma só** execução do canal (por id inteiro ou prefixo de 8+ hex, único) ou com um vídeo do catálogo do canal; ambíguo ou desconhecido fica de fora. Só banco, sem YouTube.
- `TextoMente` ganha a prop opcional `referencias`: o trecho do id vira um link com o título (o id fica na dica). Sem a prop, o comportamento atual.
- Nomes de ferramenta entre crases (`` `resumo_canal` ``) e soltos no texto antigo não são reescritos; o prompt passa a evitá-los (abaixo).

### Prompt do relatório

Em `prompts/mente_canal_sistema.md` (e onde `emitir_relatorio` é descrito), acrescentar: o relatório é lido pelo criador; o `resumo` abre com a conclusão em uma frase; não citar nomes de ferramenta; citar vídeo pelo título e execução pelo tema (o id pode vir entre parênteses depois); cada recomendação é uma ação que o criador pode fazer. Vale para relatórios novos; os antigos melhoram só pelas referências resolvidas.

### Vista "Da ideia à tese" (Por que este vídeo)

Painel lateral (drawer) aberto a partir do Vídeo de hoje, de cada item de vídeo em Decisões e agenda, e do link de cada execução da Mente em Experimentos. Foco no título ao abrir; Esc e "Fechar" devolvem o foco a quem abriu. Endereçável por `?aba=...&porque=<run_id>` para links externos.

Rota nova `GET /api/canais/{canal}/mente/execucoes/{run_id}/porque` (sob `exigir_canal`; 404 `run_desconhecida` para run de outro canal ou sem a marca `mente_canal`). Só leitura do banco e da pasta da run. Devolve, cada parte nula quando o dado não existe:

- `sessao`: id, tipo (ciclo diário, semanal, manual, pedido de vídeo), início, e o pedido do criador quando `pedido_video` (primeira mensagem).
- `pauta`: de `aprovacoes_pauta` pela `aprovacao_id` do snapshot (tema, título, pergunta, recorte, **promessa**, abertura, blocos, desfecho, perguntas de pesquisa, referências).
- `justificativa` e `licoes` (com o texto de cada lição): da entrada do passo `gerar_video` daquela sessão cuja saída tem este `run_id`.
- `fluxo`: id, nome, versão e estado atual, e a métrica-alvo efetiva.
- `acervo`: do passo `verificar_tema` da mesma sessão com o mesmo tema normalizado (`strip().casefold()`) e anterior ao `gerar_video`: consultas, `sustentado`, `recebidas`, `aprovadas`, livros distintos e as passagens aprovadas (até 15, trecho de 300 caracteres, com o caminho). Se houve mais de uma, a última antes do `gerar_video`.
- `demanda`: o bloco `demanda` dessa verificação, se houver, e os passos `pesquisar_demanda` da sessão anteriores ao `gerar_video` (termo e sugestões).
- `sinais`: lista de nomes legíveis das leituras que a sessão fez antes de gerar (ex. "Resumo do canal", "Placar dos experimentos", "Board"), derivada dos passos `ok` anteriores, sem as saídas. Mapa de rótulos no backend; ferramenta sem rótulo usa o nome.
- `tese`: a seção `## Tese` de `02-plan.md` da run (a última versão do plano, se houver mais de uma), e o eixo; nula enquanto o plano não rodou.
- `short`: para Short derivado aprovado pela Mente, `proposta_short` do snapshot (gancho, ideia, trecho) e o título do longo de origem, no lugar de pauta e acervo.

Tela, em passos numerados de cima para baixo:

1. **O que a Mente leu** — os `sinais` como etiquetas; o pedido do criador em destaque, se houver.
2. **Por que este tema** — a `justificativa` (com referências resolvidas), as lições citadas e o fluxo escolhido (nome, estado, métrica-alvo).
3. **O acervo sustenta?** — "9 de 40 passagens aprovadas, 4 livros", livros listados, passagens recolhidas ("Ver passagens"); demanda com o rótulo obrigatório "sinais relativos, sem volume de busca".
4. **A pauta** — pergunta, recorte e **promessa** (marcada como "a tese que a Mente propôs"), blocos numerados.
5. **A tese do roteiro** — a tese do plano ("a tese que o roteirista escreveu a partir da pauta e da pesquisa"), ou "o plano ainda não rodou".
6. Rodapé: links "Abrir execução" e "Ver a sessão no Histórico".

Execução antiga cujo passo `gerar_video` não existe (sessão apagada ou anterior ao registro) mostra só pauta e tese, com a nota "o raciocínio desta escolha não foi gravado".

### Decisões e agenda

Uma aba com três seções: **Pendentes** (cartões com ações, como hoje), **Agenda** (agendados com cancelamento em duas etapas, em produção, prontos: o conteúdo atual do Calendário) e **Resolvidas** (recolhidas por padrão, com contagem, as 50 mais recentes como hoje). Cada item de vídeo mostra o título e tem "Por que este vídeo". Ids de execução somem da face do cartão (ficam no link).

### Experimentos

- Cartão de cada fluxo: nome, estado, métrica-alvo efetiva, descrição em uma linha; o placar por formato com a razão em barra e `n`; ações Aprovar e Rebaixar.
- As execuções ficam recolhidas ("Ver N execuções") e, abertas, mostram **título do vídeo ou tema**, formato, estado e data, com links "Execução", "Vídeo" e "Por que este vídeo". Nada de UUID na face.
- O link "Ver análise completa" (página Fluxos) fica.

### Estudos e Histórico

- Estudos: sem mudança de conteúdo; o formulário de referência ganha rótulo e espaçamento do padrão do painel (hoje o campo é uma barra sem estilo). Fora disso, só tipografia.
- Histórico (era Log): a lista de sessões ganha o tipo em selo e, para sessões que geraram vídeo, o título do vídeo na linha; o resto como está.

### Conversa

Painel lateral à direita, aberto por "Perguntar à Mente" de qualquer aba, mantendo a conversa ao trocar de aba. Cada achado do relatório tem "Perguntar sobre isto", que abre o painel com o título do achado já escrito na caixa (sem enviar). Em largura pequena o painel ocupa a tela.

## Detalhes fixados na revisão do construtor

- **Passo `gerar_video` da run**: a sessão vem de `config_snapshot.mente_canal.sessao_id`; o passo é o de `ferramenta='gerar_video'`, `estado='ok'`, cujo `saida_json.run_id` é a run (conferido no banco: a saída traz `run_id`, `aprovacao_id`, `fluxo_id`, `versao`, `estado_fluxo`, `publicacao`; `justificativa` e `licoes` ficam em `entrada_json`, e `licoes` pode faltar quando vazia). Passos recusados ou com erro nunca contam. "Anterior ao `gerar_video`" é pela coluna `ordem`.
- **Título de uma execução** (referências, Vídeo de hoje, Experimentos, Histórico, Decisões): o título do vídeo publicado no catálogo do canal quando a run tem `publicacao.json` concluído com `video_id` no catálogo; senão o `titulo` da pauta; senão o `tema` da run. Vídeo avulso: título do catálogo. A mesma função no backend serve a rota de referências, a do porquê e o `video_recente`.
- **Ids no texto**: o painel só procura UUID inteiro, sequência de 8 a 12 hex com borda de palavra e id de vídeo de 11 caracteres `[A-Za-z0-9_-]` com borda; manda os candidatos à rota e só vira link o que a rota resolveu. O resto fica texto.
- **Vídeo de hoje**: o estado da Mente (`GET /mente`) ganha `video_recente` (nulo se não houver): a run mais recente marcada `mente_canal`, formato longo, criada nos últimos 7 dias (pedido de vídeo conta), com `run_id`, título, `criado_em`, fluxo (id, nome, estado) e `situacao`: `queued`/`running`/`paused` → "Produzindo", `completed` sem publicação → "Pronto", com publicação agendada → "Agendado", publicada → "Publicado", `failed` → "Falhou", `cancelled` → "Cancelado". Com isso são duas rotas novas e uma chave nova no estado.
- **Ações de decisão em Hoje**: o cartão de decisão de `mente-decisoes.tsx` é extraído para um componente comum, usado em Hoje e em Decisões e agenda; cada aba busca os próprios dados e, depois de uma ação, chama o `recarregar` da página (como `onMudou` hoje). "Ver todas" troca para a aba Decisões e agenda.
- **Painéis laterais**: `?porque=` é independente de `?aba=` e abre sobre a aba ativa; só um painel lateral aberto por vez (abrir um fecha o outro). `?aba=calendario` abre Decisões e agenda e rola até Agenda.
- **Conversa**: o estado sobe para a página e vive em memória (sobrevive à troca de aba, não ao recarregar), como hoje a sessão de conversa já é retomada pelo Histórico.
- **Short**: o porquê de um Short derivado usa o snapshot (`proposta_short`, `origem_run_id` com o título do longo) e os `sinais` da sessão da marca; não procura passo `gerar_video` nem verificação de acervo.
- **Relatórios antigos**: `achado.videos` ausente vale lista vazia; a ordem por confiança usa a confiança gravada (já limitada pelo código).

## O que o criador decidiu

- Caminho B (sobre A e C).
- Quer ver a lógica do tema e da tese de cada vídeo da Mente.

## Chamadas minhas (o criador pode corrigir)

- Nomes e ordem das abas, junção de Decisões com Calendário e o mapa dos `?aba=` antigos.
- "Perguntar à Mente" como ação primária; ciclo e pausa no menu "Mais" em tela estreita.
- Três achados visíveis por padrão, ordenados por confiança.
- A vista do porquê é painel lateral, não página própria, e "tese" aparece em dois momentos: a promessa da pauta (da Mente) e a tese do plano (do roteirista).
- Referências resolvidas no servidor por rota própria, não embutidas no relatório.
- Ajuste do prompt do relatório.

## Deixado ao construtor

Layout fino, espaçamentos, ícones, textos de estados vazios e de erro dentro do tom atual do painel, divisão de componentes e de tarefas, e os testes (vitest no painel, pytest nas duas rotas novas).
