# Shorts — derivados de um vídeo e do zero

Data: 2026-11-23. Estado: aprovada (2026-11-23) e implementada nas Fases 1–3 (branch feat/shorts-fase-1).

## Intenção

O canal Conquistas Cósmicas passa a publicar Shorts produzidos pelo forge. Cada
Short cumpre dois papéis ao mesmo tempo: **se sustenta sozinho** (quem nunca viu o
canal entende e sai com uma ideia completa) e **leva ao vídeo longo** (quem quer
mais tem um caminho até ele).

Um vídeo longo é fonte de **vários** Shorts. Cada Short pega uma ideia do
material — uma citação forte, um dilema, uma virada de argumento — em vez de
resumir o roteiro inteiro num trailer. A base é a pesquisa (passagens do acervo
já julgadas) e o roteiro aprovado. O texto do Short é novo, escrito para 45–60 s.

O Short também pode nascer **do zero**: tema → pesquisa → roteiro curto, sem
vídeo longo antes.

Era a frente 4 do plano de `2026-11-15-conquistas-cosmicas-roteiro-embalagem-design.md`.
As specs de acabamento e de publicação a deixaram explicitamente de fora.

## Objetivos

- A partir de uma run aprovada, o criador pede propostas, recebe **5 ideias** de
  Short e aprova quais produzir.
- Cada proposta mostra **gancho**, **trecho base** (de onde no roteiro a ideia
  vem) e **fonte** (passagem do acervo).
- Cada Short aprovado entra na **fila de produção do Studio** e é produzido na
  ordem da fila, como qualquer run.
- Short do zero pelo mesmo Studio, escolhendo o formato no "Novo vídeo".
- Saída: MP4 vertical 1080×1920, com imagens novas em 9:16, narração nova,
  legenda queimada e embalagem própria. Publicável pelo caminho de publicação
  que já existe.

## Fora do escopo

- Recortar o áudio ou o vídeo do longo. O Short sempre tem narração e imagens
  próprias.
- Reaproveitar imagens 16:9 do longo, cortadas.
- Gerar propostas ou Shorts automaticamente ao terminar uma run. Toda produção
  passa por duas aprovações do criador.
- Definir o "vídeo relacionado" do Short pela API. O YouTube só expõe isso no
  YouTube Studio (ver Publicação).
- Shorts no Board Criativo ("Próximo vídeo"). O Board continua propondo
  episódios longos.
- Thumbnail personalizada de Short.

## Anti-objetivos

- **Volume sem curadoria.** Shorts automáticos em massa são o padrão que a
  política de "conteúdo inautêntico" do YouTube desmonetiza. Por isso há duas
  aprovações humanas e nenhum disparo automático.
- **Short que só funciona para quem viu o longo.** Abertura que cita o longo,
  ou frase que depende de contexto anterior, reprova.
- **Afirmação sem passagem.** A regra do acervo vale integralmente.
- **Short que vira trailer.** Uma ideia por Short. Short que tenta cobrir a tese
  inteira não cumpre nenhum dos dois papéis.
- **Short que quebra o longo.** Nenhuma mudança neste trabalho pode alterar o
  que uma run longa produz hoje.

## Restrições do código atual

| Ponto | Hoje | Consequência |
|---|---|---|
| Dimensões | `executors/ffmpeg.py` fixa `LARGURA, ALTURA = 1920, 1080`. `StudioPreset` gera imagem 1024×576. `prompts/beats.md` manda pensar "horizontal 16:9". | Dimensões, prompt de beats e preset precisam virar parâmetro do formato. |
| Roteiro | `domain/roteiro.py`: 9 seções, 1.600–2.450 palavras. `qualidade_roteiro` bloqueia abaixo de 1.500. `ScriptExecutor` exige as 9 seções. | O Short precisa de uma arquitetura narrativa própria e de gates próprios. |
| Fluxos de geração | `domain/fluxo_geracao.py`: só instruções injetadas nas mesmas 9 seções. | Formato não é fluxo. É uma dimensão nova da run. |
| Fila | `ControlPlaneService.enfileirar` cria vídeo + run. O worker pega a próxima com `claim_next` e roda as etapas de `StageName` em ordem, com pausa, retry e checkpoints editoriais. | O Short vira run nesta mesma fila (abordagem escolhida). |
| LLM fora da fila | A análise do Board roda como `BackgroundTask` da API e toma o slot `llm` do broker quando o provider é `lm-studio` (`services/board_criativo.py`). | Precedente para gerar as propostas de Short fora da fila. |
| Publicação | `services/publicacao.py` sobe via Data API, sempre privado ou agendado. | O Short sobe pelo mesmo caminho. O vínculo com o longo é parcialmente manual. |

## Abordagens consideradas

**A. Short como run do Studio com `formato` — escolhida.**
A run ganha `formato: longo | short` e, quando derivada, a referência à run de
origem. Mesma fila, mesmas etapas. Os executores consultam um **perfil de
formato** único com:
- dimensões;
- arquitetura narrativa e limites de palavras;
- gates;
- prompt de beats;
- tamanho de imagem.

Ganhos sem trabalho extra:
- a fila roda na ordem pedida;
- pausa, retry, lease, broker de GPU, eventos, painel e publicação já existem.

Custo:
- os parâmetros hoje constantes precisam ir para o perfil;
- cada executor precisa ler o perfil em vez de testar o formato solto.

**B. Pipeline separado de Shorts.** Tabela, worker e executores próprios.
Isola o longo, mas duplica fila, lease, retry e painel. Duas filas disputariam a
GPU e deixaria de existir "uma fila na sequência", que é o pedido.

**C. Shorts como itens dentro da run do longo.** Descartada:
- obriga a reabrir uma run concluída;
- um Short que falha muda o status do longo;
- o Short do zero não tem run mãe.

O criador escolheu **A**.

## Desenho

### 1. Jornada do criador (derivado)

```
run longa aprovada (página do vídeo no Studio)
  └─ [Gerar propostas de Shorts]             ← aprovação 1
       └─ 5 propostas: gancho · trecho base · fonte
            └─ [✓] 1  [ ] 2  [✓] 3  [ ] 4  [ ] 5
               [Produzir selecionados]       ← aprovação 2
                 └─ 1 run de Short por proposta, no fim da fila
```

- Só uma run longa **concluída com a validação final aprovada** oferece "Gerar
  propostas de Shorts". É o mesmo critério que `publicacao.py` usa para
  publicar. Não se exige `aprovado` do revisor, que hoje não fica registrado
  (decisão do redator da spec).
- As propostas ficam na **página da run** em Produção (chave `run_id`), não na
  página de insights. A de insights é chaveada pelo id do YouTube e só lista
  vídeos publicados, e os Shorts podem ser produzidos antes de o longo subir
  (decisão do redator da spec).
- As propostas ficam guardadas na run longa. O criador pode aprovar 2 hoje e
  voltar depois para aprovar outra das mesmas 5, sem nova chamada de modelo.
- "Gerar outras propostas" é uma ação separada. Faz nova chamada e produz um
  lote novo. O lote anterior continua visível, com o estado de cada proposta.
- Cada proposta mostra seu estado: `proposta`, `aprovada` (com link para a run
  do Short) ou `descartada`. Aprovar a mesma proposta duas vezes não cria uma
  segunda run.

### 2. Jornada do criador (do zero)

O formulário "Novo vídeo" ganha a escolha **Longo / Short**. Short do zero
segue o caminho da run longa com o perfil curto:
- tema obrigatório, como hoje no Studio;
- pesquisa no acervo, plano, roteiro curto, revisão, mídia, áudio, imagens,
  montagem e validação.

O fluxo de geração (`padrao`, `comentarios`, `gancho-inicial`) continua
selecionável. Suas instruções são injetadas no roteiro curto do mesmo jeito.

### 3. Proposta de Short

Uma chamada de modelo lê o roteiro aprovado e as notas de pesquisa da run e
devolve 5 propostas. Cada uma tem:

- `gancho`: a primeira frase falada, como ficaria no Short;
- `ideia`: uma linha dizendo o que o Short entrega sozinho;
- `trecho_base`: a seção do roteiro (de `SECOES_NOMES`) e um trecho literal
  dela;
- `fontes`: um ou mais `PassageOut.path` presentes na pesquisa da run.

Validação por código antes de mostrar, com uma nova tentativa (que recebe os
achados) se reprovar:
- `trecho_base.trecho` existe literalmente na seção indicada;
- toda `fonte` existe nas passagens da run;
- o `gancho` não cita o vídeo longo ("neste vídeo", "no vídeo completo" etc.)
  nem começa com saudação, como já faz o gate do Gancho longo;
- as 5 ideias são distintas, sem duas propostas com o mesmo trecho base.

Proposta que continua inválida depois da nova tentativa é descartada. Se
sobrarem menos de 5, o Studio mostra as que sobraram e diz quantas caíram e
por quê. Se não sobrar nenhuma, a geração falha com mensagem clara. A run longa
não muda em nenhum caso.

A geração roda fora da fila, como a análise do Board: `BackgroundTask` da API,
tomando o slot `llm` do broker quando o provider é `lm-studio`. São segundos de
modelo e não justificam esperar a fila inteira.

### 4. Run de Short

Snapshot da run (`config_snapshot`):
- `formato: "short"`;
- derivado: `origem_run_id` e a `proposta_short` aprovada, copiada inteira;
- do zero: só `formato`.

O Short é um **vídeo próprio** (linha própria em `videos`), porque vira um
upload próprio no YouTube. A ligação com o longo precisa ser consultável sem
varrer snapshots: a página do longo lista seus Shorts e a publicação do Short
precisa do longo.

Etapas, na mesma ordem de `StageName`:

| Etapa | Derivado | Do zero |
|---|---|---|
| preparação | igual | igual |
| pesquisa | **sem chamada ao acervo.** Copia da run de origem as passagens das `fontes` da proposta, mais as citadas no `trecho_base`. | pesquisa normal, com queries para um tema curto |
| roteiro | escritor curto, a partir da proposta, do trecho base e das passagens copiadas; revisão com o perfil curto | plano → escritor curto → revisão, perfil curto |
| plano_midia | beats 9:16 e embalagem de Short | igual |
| áudio | TTS dos blocos, mesma voz do canal | igual |
| imagens | imagens novas 9:16, mesmo estilo visual | igual |
| montagem | 1080×1920, legenda queimada, trilha | igual |
| validação | gates do perfil curto | igual |

Pesquisa durante o roteiro do derivado (decisão do redator da spec):
- O escritor recebe primeiro as passagens da proposta e tem disponível o pool
  inteiro de passagens já julgadas da run de origem.
- Se o escritor ainda sinalizar `falta_pesquisa`, ou o revisor preencher
  `verificar`, o grafo faz a busca dirigida no acervo, como no longo. A
  proibição de chamar o acervo vale só para a etapa de pesquisa inicial.
- Bloquear a busca deixaria o Short sem como cumprir a regra de "nenhuma
  afirmação sem passagem".

Fluxo de geração do derivado (decisão do redator da spec): herda o
`fluxo_geracao` da run longa, copiado para o snapshot do Short. Assim a medição
por fluxo compara o Short com o longo que o originou.

Checkpoints editoriais na run de Short:
- `propostas_editoriais` e `conflito_pauta` não se aplicam ao derivado. A tese
  e o recorte já foram decididos no longo e na proposta aprovada.
- No do zero, a revisão editorial segue opcional, como no longo.
- `previa_abertura` não se aplica. O Short inteiro tem a duração de uma
  abertura, e o vídeo pronto já é a prévia.

### 5. Roteiro curto

Arquitetura narrativa própria, no mesmo formato de `ARQUITETURA`. A proposta é
três seções:

| Seção | Papel | Alvo |
|---|---|---|
| Gancho | tensão na primeira frase; sem saudação, sem "neste vídeo" | 12–30 palavras |
| Núcleo | a ideia, sustentada por passagem; uma citação no máximo | 70–110 palavras |
| Fecho | resolve o gancho; no derivado, uma frase calma apontando o vídeo completo | 20–35 palavras |

- Total de 110–160 palavras, ≈ 45–60 s a 150 palavras/min.
- A voz é a de `skills/canal.md`: segunda pessoa, calma, sem hype.
- No derivado, a referência ao longo aparece **só no Fecho**, nunca antes. No
  do zero não há referência a vídeo longo.
- O revisor confere o mesmo que confere no longo (afirmação sem passagem,
  citação literal, tradução anunciada) e, além disso:
  - o Short se sustenta sem o longo;
  - entrega uma ideia só;
  - o gancho cumpre o que promete.
- Gates bloqueantes:
  - total fora de 100–175 palavras;
  - Gancho com saudação ou citando vídeo;
  - referência ao longo fora do Fecho.
- `citacoes.json` sai por código, como hoje.

### 6. Mídia, montagem e acabamento

- **Imagens:** 9:16, geradas pelo provider de imagem atual. O tamanho vem do
  perfil e precisa respeitar a VRAM da RX 580, que é o limite da GPU local.
  O prompt de beats do perfil curto pede composição vertical, sujeito no terço
  central e espaço livre embaixo para a legenda. Cerca de 5–8 beats por Short.
- **Montagem:** 1080×1920, o mesmo Ken Burns e o mesmo crossfade, com
  parâmetros vindos do perfil.
- **Legenda queimada estilo Shorts:** grupos curtos (1–3 palavras) aparecendo
  no ritmo da fala, em fonte grande, na área central-baixa e fora da faixa que
  a interface do YouTube cobre. Os tempos vêm de `linha_tempo`, repartidos
  dentro do bloco como a legenda `.srt` já faz. O `.srt` não é enviado ao
  YouTube: o vídeo já tem legenda e o CC duplicaria o texto.
- **Trilha:** a mesma escolha e a mesma mixagem do longo.
- **Cartões de fonte:** só rodapé discreto com obra e autor. Cartão de tela
  cheia não cabe em 50 s.
- **Sem capítulos e sem thumbnail.**

### 7. Embalagem do Short

Uma chamada de modelo, como `embalagem.py`, com perfil próprio:
- título de até 100 caracteres;
- descrição: abertura, fontes vindas de `citacoes.json` e, no derivado, uma
  linha com o título e o link do vídeo longo (texto — link em descrição de
  Short não é clicável no feed);
- tags.

Sem capítulos, thumbnail ou comentário fixado. `qualidade_embalagem` ganha os
limites do perfil curto.

### 8. Publicação

- Mesmo caminho de hoje (`forge publicar` e aba Publicação): sempre privado ou
  agendado.
- Um Short **derivado** só pode ser publicado quando se conhece o `video_id` do
  longo de origem. Antes disso o Studio bloqueia e explica. O `video_id` vem de
  `video/publicacao.json` da run longa. Se o longo foi enviado à mão, ou antes
  desta feature, o criador informa o link do longo uma vez na página do Short
  (decisão do redator da spec).
- **O Short vai ao ar depois do longo**, nunca antes:
  - longo já público: o Short pode ser privado ou agendado para qualquer data;
  - longo agendado: a data do Short precisa ser igual ou posterior à do longo,
    e o Studio recusa uma data anterior;
  - longo privado sem data: o Short só pode subir como privado.
- A descrição recebe o link real do longo no momento do envio.
- A aba Publicação do Short mostra um passo manual: "Vincular vídeo relacionado
  no YouTube Studio", com o título do longo pronto para buscar. É limite do
  YouTube: a Data API não define esse campo ([ajuda do Google](https://support.google.com/youtube/answer/14075157)).
- Agendamento: ao publicar um Short derivado, o Studio sugere a próxima data
  livre, espaçada de 2 a 3 dias do longo e dos Shorts irmãos já agendados.
  O criador ajusta.
- O mesmo `publicacao.json` guarda o estado. A retomada continua sem subir um
  segundo vídeo.

### 9. Painel

- Página da run longa (Produção): seção **Shorts**, com o botão "Gerar propostas", os
  lotes de propostas com seleção e "Produzir selecionados", e a lista de Shorts
  já produzidos com estado e link.
- Fila e histórico: o Short aparece como qualquer run, com uma marca "Short" e,
  se for derivado, o título do longo de origem.
- Página da run de Short: prévia vertical do MP4 e aba Publicação com o
  checklist acima.

## Sucesso

- De uma run longa aprovada, o criador chega a dois Shorts publicados
  (privados) sem sair do Studio, exceto pelo passo do vídeo relacionado.
- Nenhuma afirmação de Short sem passagem; `citacoes.json` resolve todas.
- Cada Short faz sentido para quem não viu o longo. A revisão confere e o
  criador confirma na prévia.
- Toda run longa produz exatamente o que produz hoje: a suíte atual passa sem
  ajuste de expectativa.
- Medição de resultado (views do Short e cliques no vídeo relacionado): pelo
  registro manual de desempenho que já existe. Automação fica para depois.

## O que fica para o construtor

- Onde o perfil de formato mora e como os executores o recebem. Regra: nenhum
  executor testa `formato` solto; ele lê o perfil.
- Como guardar propostas, lotes e o vínculo proposta → run, com aprovação
  idempotente.
- Como tornar consultável o vínculo Short → longo (coluna nova ou tabela),
  incluindo a migração.
- O que acontece com propostas existentes se o roteiro do longo for refeito.
  Expectativa: lote marcado como desatualizado, nunca apagado.
- O tamanho exato da imagem 9:16 por provider, dentro do limite de VRAM.
- O estilo exato da legenda queimada (fonte, contorno, posição), dentro do
  descrito acima.
- Prompts novos (`propostas_short.md`, `write_short.md`, `beats_short.md`,
  `embalagem_short.md`) e a skill do revisor para o Short, nos mecanismos de
  prompt e skill que já existem.
