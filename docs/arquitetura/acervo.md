# Acervo ([services/acervo.py](../../src/forge/services/acervo.py))

A pesquisa não usa a web. Um serviço externo, `acervo`
(`FORGE_ACERVO_URL`, default `http://127.0.0.1:8000`), indexa livros de domínio
público e devolve passagens com caminho canônico estável (`PassageOut.path`) —
é esse caminho que o roteiro cita. O forge só consome: ingestão de livros é do
acervo (`POST /books/{book_id}/ingest`), não daqui.

Acervo fora do ar levanta `AcervoIndisponivel`. Não existe fallback para busca
web: um fallback silencioso reintroduziria exatamente a fonte não-citável que
este desenho elimina.

Depois da busca, um juiz de relevância (`FORGE_JUIZ_RELEVANCIA`, ligado por
padrão) decide quais passagens realmente respondem — busca semântica devolve
pontuação alta para material fora de assunto. Ele julga contra as queries e,
no handoff `review → research`, contra o `pedido` dirigido; não contra o tema
nu. Uma chamada por pesquisa, com o pool fundido: a atribuição de lacuna por
query é aproximada por isso, e `_julgar_e_registrar` diz onde.

O juiz é opcional e o roteiro não é. Chamada que estoura mantém todas as
passagens e não registra lacuna nenhuma; um veredicto que reprova um pool de
uma dúzia ou mais inteiro é lido como juiz quebrado, não como lacuna
(`POOL_MINIMO_PARA_DESCONFIAR_DO_JUIZ`) — sem esse piso, um veredicto ruim
produzia roteiro sem fonte alguma.

Os dois arquivos de realimentação ([services/lacunas.py](../../src/forge/services/lacunas.py))
não recebem os mesmos casos. `unanswered_questions.txt` é do acervo (só a
pergunta, deduplicada — aquele projeto lê o arquivo de volta), e só recebe a
rejeição do juiz, que é a única lacuna que o acervo não detecta sozinho: a
busca que não casa com nada ele já registra ele mesmo. A evidência completa de
todos os casos vai para `respostas_ruins.jsonl` ao lado. O append à pergunta
vai sob `FileLock` — no Windows o modo `a` não é atômico entre processos — e
nenhuma das duas escritas pode derrubar o roteiro.
