# Edição do vídeo depois de gerado

Data: 2026-12-02. Estado: rascunho para aprovação.

## Intenção

O criador vê o vídeo pronto (ou pausado/falho) e quer corrigir pedaços sem
refazer tudo. Os três casos reais que motivaram:

1. Uma imagem saiu errada.
2. A legenda queimada mostra palavras demais (ou de menos) por vez.
3. O tempo de imagem parada depois da última palavra (a cauda) não ficou bom.

Hoje o Studio só sabe refazer uma etapa inteira, com a mesma entrada. Para
imagem isso não adianta: o cache dos providers é indexado por (prompt,
semente), a run tem uma semente só, e refazer Imagens devolve a mesma imagem
errada. Legenda e cauda não têm controle na tela.

## Objetivos

- Refazer **uma ou várias imagens** de uma run, cada uma de dois jeitos:
  - mesmo prompt, semente nova;
  - prompt editado pelo criador.
- Mudar, por run, **quantas palavras aparecem por vez na legenda queimada**.
- Mudar, por run, **a cauda final** (segundos de imagem depois da última
  palavra), **no longo e no Short**.
- Cada edição aplica e refaz só o necessário, numa ação só: salvar a edição e
  invalidar a etapa certa acontecem na mesma transação. Não existe edição
  salva sem refazer, nem refazer sem a edição.

## Fora do escopo (v1)

- Editar texto da narração, trecho de áudio, roteiro, citações ou embalagem.
- Refazer um trecho de áudio isolado (só a etapa Áudio inteira, como hoje).
- Refazer a thumbnail por esta tela.
- Voltar para a imagem anterior com um clique (ver "Decisões do builder").
- Edição pela Mente do canal: só o criador edita.
- Reenviar ao YouTube: run já publicada pode ser editada, mas o vídeo no
  YouTube continua o antigo (a tela avisa).

## Anti-objetivos

- Refazer imagem que devolve a mesma imagem (cache): seria a feature não
  funcionando, mesmo com tudo "verde".
- Editar uma imagem e ver as outras regeradas/alteradas.
- Mudar a legenda e a montagem reaproveitar o `final.mp4` antigo porque o
  hash não mudou.

## Como funciona hoje (o que a mudança toca)

- Refazer etapa: `ControlPlaneService.request_retry_stage`
  (`services/control_plane.py`), aceito com a run `paused`, `failed` ou
  `completed`; invalida a etapa e o fecho de dependentes
  (`dependentes_de`). Imagens invalida Montagem e Validação; Áudio fica.
- Imagens (`executors/imagens.py`): `prepare` monta um item por beat de
  `video/midia.json`, com `input_hash` de `beat.id + cache_key(prompt,
  settings.image_seed, preset)`; `execute` usa a semente de
  `config_snapshot["image_seed"]` ou da configuração. **Já existe
  divergência**: `prepare` ignora a semente do snapshot. Os três providers
  (`comfy`, `codex_images`, `codex_native_images`) têm cache por
  (prompt, semente).
- Montagem (`executors/montagem.py`): `_cauda` já lê
  `config_snapshot["cauda_final_segundos"]` antes da configuração, mas só
  quando `perfil.cauda_final` (falso no Short). `_acabamento_hash` já inclui
  cauda e crossfade.
- Legenda queimada (`services/legenda_short.py`): grupos de até
  `PALAVRAS_MAXIMO = 3`, fixo.
- Validação: `video_duration_too_long` compara a duração do `final.mp4`
  (com a cauda) contra 180 s no Short.

## Abordagens consideradas

- **A (escolhida): ajustes por run no `config_snapshot`, gravados pelo
  mesmo comando que refaz a etapa.** Os executores leem o ajuste da run antes
  da configuração, como a cauda já faz. Imagens não tocadas saem do cache do
  provider. Pouco código novo, reaproveita o retry e a invalidação que já
  existem.
- B: rota "refazer item" que zera um beat no manifesto. Mais trabalho e não
  resolve a semente: o item refeito volta do cache igual. Descartada.
- C: editar `video/midia.json` direto. É artefato com sha256 verificado no
  checkpoint; editar no lugar briga com `verified_artifact_file`. Descartada.

O criador escolheu A.

## Desenho

### Dados (no `config_snapshot` da run)

- `palavras_legenda`: inteiro de 1 a 8. Ausente = `PALAVRAS_MAXIMO` (3).
- `cauda_final_segundos`: já existe como chave lida; de 0 a 20 (mesmos
  limites de `Settings.cauda_final_segundos`).
- `beats_editados`: `{beat_id: {"semente": int, "prompt": str | null}}`.
  `prompt` nulo = usa o prompt do plano. Ausente = beat como o plano gerou.

### Semente nova

A semente de um beat refeito é gravada explícita no snapshot, nunca
derivada na hora, para a montagem ser reproduzível. Cada pedido de "refazer
com mesmo prompt" gera uma semente diferente da que o beat tem hoje
(aleatória, 32 bits). Editar o prompt também troca a semente (prompt novo já
muda o cache; semente nova evita colar no visual da anterior).

### Imagens

- `prepare` e `execute` passam a usar o mesmo par efetivo por beat:
  `prompt = beats_editados[id].prompt or beat.prompt`,
  `semente = beats_editados[id].semente or semente_da_run`. Isso entra no
  `input_hash` do item, e corrige a divergência atual de semente.
- Beats não editados mantêm prompt e semente: o provider devolve do cache,
  sem gerar. O modelo de imagem pode subir uma vez só para a imagem trocada.
- Prompt editado não passa pelo modelo do plano de mídia: vai como o criador
  escreveu (com o preset visual do formato, como os outros).

### Legenda

`_legenda_queimada` e `legenda_short` recebem `maximo` da run
(`palavras_legenda`). O valor entra em `_acabamento_hash`. O `.srt` enviado
ao YouTube segue por frase e não muda.

### Cauda no Short

O Short passa a aceitar cauda. Padrão do Short continua 0 (volta em loop,
como hoje); o longo continua com o padrão da configuração (3 s). Na prática:
o perfil ganha o padrão próprio da cauda (longo: `Settings`; Short: 0) e
`_cauda` lê snapshot → padrão do perfil. Com cauda > 0 o Short ganha o mesmo
acabamento do longo (último clipe estendido, trilha descendo, fade para o
preto no fim). A validação continua medindo o `final.mp4` inteiro: um Short
de 175 s com 10 s de cauda passa de 180 s e é reprovado; a tela mostra a
duração da narração para o criador saber quanto cabe.

### Comando

Novo comando, ao lado do retry: `POST /api/runs/{id}/edicao`, com
`Idempotency-Key`. Corpo:

```json
{
  "palavras_legenda": 2,
  "cauda_final_segundos": 1.5,
  "beats": [
    {"id": "b07", "prompt": null},
    {"id": "b12", "prompt": "nebulosa vista de dentro, tons frios"}
  ]
}
```

Todos os campos são opcionais; corpo sem mudança é 422. Numa transação
`immediate`, o serviço:

1. confere a run (mutável, `paused`/`failed`/`completed`, mesmas regras e
   travas editoriais do retry);
2. confere que cada `beats[].id` existe no `midia.json` corrente (senão 422
   `beat_desconhecido`) e que prompt editado não é vazio;
3. grava as chaves no snapshot, sorteando a semente nova de cada beat;
4. invalida a partir de **Imagens** se há beat, senão a partir de
   **Montagem** (legenda e cauda só refazem Montagem e Validação);
5. enfileira a run e grava um evento `run.editada` com o que mudou.

Refazer Plano de mídia (ou qualquer etapa antes dele) apaga
`beats_editados`: os ids dos beats mudam e um ajuste órfão apontaria para a
imagem errada. Legenda e cauda sobrevivem.

### Painel

- Aba **Imagens** da run: cada imagem ganha "Refazer" e "Editar prompt"
  (mostra o prompt atual, editável). As escolhas se acumulam numa barra
  "N imagens para refazer · Aplicar", para várias imagens custarem uma
  remontagem só.
- Aba **Vídeo**: bloco "Acabamento" com "Palavras por vez na legenda" e
  "Segundos depois da última palavra" (no Short também), e "Aplicar e
  remontar".
- Os controles só ficam ativos com a run `paused`, `failed` ou `completed`.
  Com a run rodando, a tela diz para pausar antes.
- Run com publicação concluída: aviso "O vídeo no YouTube não muda; este
  novo arquivo fica só no Studio".

## Pontos fechados depois da revisão

- **Reaproveitamento dos beats não editados**: a etapa refeita nasce sem
  work items, então quem evita regerar é o cache do provider. No Codex o
  recibo (`<imagem>.codex.json`) fica ao lado da imagem, dentro da run, e
  confere `cache_key` e sha256; no ComfyUI fica na biblioteca local. Cache
  apagado regenera aquele beat: aceito, não é caso a cobrir.
- **Codex e semente**: no Codex a semente só entra na chave do cache, não no
  modelo. Semente nova = gerar de novo; a geração do Codex já varia de uma
  chamada para outra. "Refazer" promete uma geração nova, não uma diferença
  visual garantida. Teste de "não devolve a mesma imagem" é sobre a chave e a
  chamada ao provider, não sobre pixels.
- **Thumbnail**: a base dela usa a semente da run e o prompt da embalagem,
  que a edição não toca. Num refazer de Imagens a base volta do arquivo
  `base-<marca>.png` e só a composição local é refeita, igual. Nada a fazer.
- **Quando o comando é aceito**: run `paused`, `failed` ou `completed`, sem
  `aguardando_editorial` (409 com a mensagem da trava) e com
  `video/midia.json` legível (senão 409 `sem_plano_midia`). Legenda e cauda
  sozinhas exigem o mesmo: sem plano não há o que montar.
- **Caminho do comando**: a invalidação reaproveita o mesmo código do retry
  (fecho de dependentes, artefatos invalidados, irmã parada reaberta com
  `_reabrir_etapa_parada`, limpeza das chaves editoriais). Extrair isso para
  uma função comum; `/edicao` só acrescenta a validação e a gravação das
  chaves antes.
- **Cauda do Short**: o criador pediu. Padrão 0 mantém o loop; com cauda > 0
  vale o acabamento do longo, fade incluso. Erro (180 s) e aviso (75 s) medem
  o `final.mp4` com a cauda.
- **O que sobrevive**: refazer Plano de mídia ou antes limpa só
  `beats_editados`. Refazer etapa pelo botão antigo mantém as três edições.
  Não há "desfazer tudo": para voltar, o criador põe o valor de antes.
- **Semente**: ausência é `is None`, nunca falsidade; o sorteio exclui a
  semente atual do beat.

## Decisões do builder

- Nome exato das chaves, códigos de erro e rótulos, seguindo o português
  dos arquivos vizinhos.
- Se o comando é um `CommandType` novo ou reaproveita `RETRY_STAGE` com
  `result` carregando a edição.
- Voltar à imagem anterior: não há botão. O arquivo antigo pode seguir no
  cache do provider, mas restaurá-lo fica para depois.
- Testes: mudança de prompt e de semente mudam o `input_hash` só do beat
  editado; beats não editados reaproveitam; `palavras_legenda` muda o hash
  da montagem; Short com cauda gera vídeo com cauda; retry de Plano de mídia
  limpa `beats_editados`.
