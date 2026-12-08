# Acabamento do vídeo (montagem e imagens)

Nenhuma etapa nova no Studio: a montagem e as imagens ganharam o acabamento, e
nada disso chama modelo. [services/linha_tempo.py](../../src/forge/services/linha_tempo.py)
dá o início e o fim reais de cada bloco a partir dos WAVs; cartões, legenda e
capítulos leem dela, para nunca discordarem do áudio.

- **Crossfade** ([executors/ffmpeg.py](../../src/forge/executors/ffmpeg.py),
  `crossfade_videos`): cada clipe leva `crossfade_segundos` a mais (menos o
  último) e um passe único encadeia `xfade` com offset na duração nominal
  acumulada — a linha do tempo fica igual à da narração. Preto só na abertura e
  no fim. O grafo vai em arquivo (`-/filter_complex`) por causa do limite de
  linha de comando do Windows.
- **Cauda** (`FORGE_CAUDA_FINAL_SEGUNDOS`, padrão 3 no longo; `PerfilFormato.cauda_padrao_segundos`
  vale 0.0 no Short, que só a ganha se a edição pedir, e `None` no longo = Settings):
  o último clipe ganha esse
  tempo depois da última palavra, a mixagem vai até o fim dele (voz completada
  com silêncio, trilha descendo) e o fade para o preto fica no fim da cauda.
  O `final.mp4` grava `cauda_segundos` no metadado, e a validação a desconta ao
  comparar a duração do vídeo com a de `narration.wav`.
- **Trilha** ([services/trilha.py](../../src/forge/services/trilha.py)): faixa de
  `FORGE_TRILHAS_DIR` (subpasta do eixo tem preferência), escolhida pelo hash do
  id da run. `mix_audio` normaliza a voz a −14 LUFS e abaixa a trilha sob ela
  (`sidechaincompress`). `<faixa>.txt` vira `Música: ...` na descrição. O
  pipeline não baixa nem gera música: licença é do usuário. `narration.wav`
  continua sendo a voz pura — a validação mede nela.
- **Cartões de fonte** ([services/cartoes.py](../../src/forge/services/cartoes.py)):
  `video/cartoes.ass`, queimado no passe de crossfade. Só aparece o que
  `citacoes.json` resolve; caminho sem entrada não gera cartão. Paráfrase vira
  rodapé quando a obra muda ou na primeira citação da seção; literal/tradução
  até 220 caracteres ocupa a tela.
- **Legenda** ([services/legendas.py](../../src/forge/services/legendas.py)):
  `video/legendas.srt`, por frase, tempo repartido por caracteres dentro do
  bloco, enviada ao YouTube. É a única peça do acabamento que reprova a montagem,
  junto com a legenda queimada.
- **Legenda queimada** ([services/legenda_short.py](../../src/forge/services/legenda_short.py)):
  `video/legenda-queimada.ass`, grupos de palavras (padrão 3, `palavras_legenda`
  da run) em branco com contorno, no longo e no Short (`perfil.legenda_queimada`); tamanho e margem
  vêm do perfil (`legenda_tamanho`, `legenda_margem_v`: no longo, acima do
  rodapé de fonte; no Short, acima da interface do YouTube). Some durante o
  cartão de citação em tela cheia, para a frase não aparecer duas vezes. Falha
  reprova a montagem com `legenda_queimada_falhou`.
- **Thumbnail** ([services/thumbnail.py](../../src/forge/services/thumbnail.py)): a
  etapa de imagens gera a base pelo provider e desenha o texto por código
  (Pillow) em `video/thumbnail.jpg`, 1280×720, abaixo de 2 MB. Não é item do
  plano: falha vira o aviso `thumbnail_ausente`.
- **Edição do vídeo** ([domain/edicao.py](../../src/forge/domain/edicao.py),
  `ControlPlaneService.editar_run`, `POST /api/runs/{run_id}/edicao`): ajuste
  depois de gerado, sem refazer a run. Três chaves no snapshot:
  `palavras_legenda` (1–8, ausente = 3; `PALAVRAS_MAXIMO` em
  [services/legenda_short.py](../../src/forge/services/legenda_short.py), entra no hash
  do acabamento e só mexe na legenda queimada, nunca no `.srt`),
  `cauda_final_segundos` (0–20; o Short passa a aceitar cauda, e a validação de
  180 s/75 s mede o `final.mp4` com ela) e `beats_editados`
  (`{beat_id: {"semente", "prompt"}}`). Imagens usa o par efetivo de
  `beat_efetivo` em `prepare` e `execute`; a semente da run vem de `image_seed`
  do snapshot (com `is None`) ou da configuração, e beats não editados voltam do
  cache do provider. "Refazer" sorteia semente nova (`secrets.randbelow(2**31)`,
  diferente da atual) só quando o comando é criado, então o replay não sorteia;
  prompt nulo mantém o atual, editado ou não. Aceita run `paused`/`failed`/
  `completed` sem `aguardando_editorial`; editar imagem exige `plano_midia`
  concluído (409 `transition_invalid`, "Conclua o plano de mídia antes de refazer
  imagens"); `video/midia.json` ausente ou ilegível recusa qualquer edição com
  409 `sem_plano_midia` (na rota); corpo sem mudança é 422 `edicao_vazia`, beat
  inexistente 422 `beat_desconhecido`. Parte de Imagens se há beat, senão de
  Montagem, pela invalidação que o retry também usa (`_reiniciar_a_partir_de`);
  retry de Plano de mídia (ou antes) no fecho apaga só `beats_editados`. Evento
  `run.editada`. A prévia da abertura leva a semente da revisão pelo próprio
  item. Painel: aba Imagens (Refazer, Editar prompt, barra "N imagens para
  refazer · Aplicar · Descartar") e bloco Acabamento da aba Vídeo, só com a run
  parada/falha/concluída e com aviso se já publicada. A Mente não edita.

Trilha, cartões, thumbnail e capítulos reais nunca derrubam a etapa: viram
achados num gate aprovado (`trilha_ausente`, `cartoes_ausentes`,
`capitulos_estimados`). A aba Publicação do painel
([web/components/publication.tsx](../../web/components/publication.tsx)) lê esses
artefatos; `GET /artifacts/{id}/content?download=1` responde com
`Content-Disposition`, porque painel e API ficam em portas diferentes.
