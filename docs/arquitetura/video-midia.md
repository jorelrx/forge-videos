# Vídeo: broker, plano de mídia e manifesto

`forge roteiro` grava, além do roteiro, `<run>/video/midia.json` — os blocos de
narração com tags de controle do TTS e um prompt de imagem por beat visual. É o
último artefato que exige LLM.

Os blocos de narração são cortados por código
([narracao/fatiar.py](../../src/forge/narracao/fatiar.py)), não pelo modelo: fatiar é
operação determinística, e pedi-la a um LLM custou, uma vez, 85 palavras de um
roteiro de 1079. A rubrica de cena entre parênteses e a ênfase markdown são
retiradas — nenhuma das duas é narração. `_conferir_cobertura` recusa o plano
cujos blocos não reproduzam o roteiro palavra por palavra.

O modelo é chamado uma vez por seção e só para propor os beats de imagem,
recebendo os blocos já prontos e a rubrica do autor como semente visual.

**Etapas em paralelo no Studio** ([services/worker.py](../../src/forge/services/worker.py)):
o grafo `DEPENDENCIAS` ([domain/operacao.py](../../src/forge/domain/operacao.py))
substitui a ordem como dependência, então refazer Áudio não invalida Imagens.
As etapas prontas rodam juntas quando no máximo uma usa recurso local
([domain/paralelismo.py](../../src/forge/domain/paralelismo.py) escolhe o grupo);
hoje é Áudio + Imagens com `image_provider="codex"`.
`FORGE_ETAPAS_PARALELAS=false` volta ao sequencial. O worker decide o grupo
com as `Settings` lidas na subida dele, enquanto cada processo filho relê o
`.env`: depois de mudar `FORGE_IMAGE_PROVIDER` ou `FORGE_ETAPAS_PARALELAS`, é
preciso reiniciar o worker. A falha de uma etapa não cancela a irmã, e a pausa
só se aplica quando o grupo fecha; uma etapa que falha com a pausa já aceita
fecha pausada, mas guarda a falha e emite `stage.failed`. O aceite está em
[tests/services/test_worker_acceptance.py](../../tests/services/test_worker_acceptance.py)
e, com os executores reais das oito etapas, em
`test_run_longa_roda_audio_e_imagens_codex_em_paralelo`
([tests/services/test_executors_acceptance.py](../../tests/services/test_executors_acceptance.py)).

[gpu/broker.py](../../src/forge/gpu/broker.py) mantém **um** consumidor de GPU
residente por vez (`llm`, `tts`, `imagem`), com lock de arquivo em
`output/.gpu.lock`. A troca acontece por fase, nunca por item. Os liberadores
reais estão em [gpu/liberadores.py](../../src/forge/gpu/liberadores.py) e confirmam a
VRAM de volta antes de devolver o slot.

**TTS** ([executors/audio.py](../../src/forge/executors/audio.py),
[executors/audiocpp_server.py](../../src/forge/executors/audiocpp_server.py)): a etapa
de áudio sobe um `audiocpp_server` residente (o Higgs carrega uma vez, ~8 s na
RX 580) e faz um pedido HTTP por trecho, com as sementes `tts_seed`, 1042, 2042.
Qualquer falha de trecho que não seja do servidor (max_tokens, silêncio, 500
genérico) troca de semente; o trecho que esgota as sementes na GPU vai para uma
thread de CPU com servidor próprio, em paralelo — a GPU segue nos trechos
seguintes; só a thread principal emite eventos. O 500 genérico entra aí porque
o OOM do Vulkan ao reconstruir o KV cache (depois de uma semente que correu até
o max_tokens) chega assim: o texto do OOM fica só no stdout do servidor. Queda
do servidor, ou OOM reconhecido no corpo da resposta, reinicia o processo uma
vez por backend. Armadilha do contrato:
`voice_ref`/`reference_text` vão no nível de cima do JSON — dentro de `options`
o servidor os ignora e devolve 200 com voz não clonada; cada subida faz uma
sonda que exige 500 para um `voice_ref` inexistente. Os PIDs ficam em
`output/.tts-servidor.json`, e `liberar_tts` encerra o servidor órfão (só se a
linha de comando ainda for `audiocpp_server`).

[services/manifesto.py](../../src/forge/services/manifesto.py) dá estado próprio a cada
bloco e cada beat; [services/runner.py](../../src/forge/services/runner.py) consome os
pendentes agrupados por tipo, tomando o slot uma vez por grupo e regravando o
manifesto depois de cada item. Os executores de áudio e imagem entram por
injeção.
