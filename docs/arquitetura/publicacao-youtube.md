# Publicação no YouTube ([services/publicacao.py](../../src/forge/services/publicacao.py))

`forge publicar <run>` ou o botão da aba Publicação sobem uma run aprovada
pela YouTube Data API ([services/youtube.py](../../src/forge/services/youtube.py),
httpx puro). A retomada usa o canal gravado no estado.

**Login único** (spec [2026-12-01-login-unico-design.md](../superpowers/specs/2026-12-01-login-unico-design.md)):
uma só credencial de canal, `acesso_canais`
([repositories/acesso_canais.py](../../src/forge/repositories/acesso_canais.py)), lida
por painel, Mente, estudos, experimentos, CLI (`forge publicar`,
`forge auth youtube status`) e a sonda "YouTube" do Sistema
(`vinculos_da_instalacao`: entre contas, o vínculo utilizável mais recente do
canal). "Entrar com Google" pede só identidade (`openid profile`); se a conta não
tem canal `conectado`, o callback encadeia na mesma aba o passo do canal
([services/vinculo_google.py](../../src/forge/services/vinculo_google.py),
[api/routes/youtube.py](../../src/forge/api/routes/youtube.py)): cliente web do
Studio, PKCE, `access_type=offline` + `prompt=consent`, sempre `ESCOPOS_CANAL`
(upload, force-ssl, readonly, yt-analytics.readonly), pelo **mesmo**
`redirect_uri` já registrado (`/api/sessao/google/callback`). Identidade e canal
são dois consentimentos de propósito: com conta de marca, pedir YouTube junto
devolve outro `sub` e criaria uma conta órfã. A tentativa (`tentativas_oidc`,
v16) tem `tipo` (`sessao`/`canal`), o PKCE e o digest da sessão que pediu; o
callback recusa cookie de outra sessão (`sessao`, sem gravar nada). Falha (`recusado`, `escopo`,
`canal_diferente`, `falhou`) volta ao `retorno` com `?vinculo=<codigo>`, loga
`youtube_vinculo_falhou` e nunca toca o vínculo anterior; o painel lê o código
uma vez e o tira da URL. `conectado` no painel = credencial utilizável **e**
`ESCOPOS_CANAL` gravados; vínculo antigo sem Analytics aparece para reconectar.
Reconectar ou vincular outro canal é só um link (`/api/youtube/google?retorno=&canal=`)
no aviso do cabeçalho e em "Gerenciar canais"; Publicação, Indicadores e Mente
apenas apontam para o aviso. O token grava `"cliente": "studio"` e renova pelo
cliente web; vínculo anterior ao login único (sem o campo) renova pelo
`client_secret.json` desktop até a próxima reconexão. Credencial só se abre por
`credenciais_google(path, settings)`. Refresh recusado (`invalid_grant`) na cópia
de upload (`AcessoCanais.credenciais`) marca também o vínculo vivo
(`ao_revogar`), para o aviso do cabeçalho aparecer já na falha da publicação. A
sonda de saúde lê o banco sem migrar (`vinculos_instalados(migrar=False)`). Não há mais loopback, `LoginGoogle` nem o
índice legado `canais.json` (fica no disco, não é lido); `forge auth youtube
login` só aponta o Studio. Refresh token que expira em 7 dias é o app OAuth em
modo "Teste" no Google Cloud, não o código. Sempre privado
ou agendado. `video/publicacao.json` é o estado: a retomada reusa a sessão de
upload retomável e nunca sobe um segundo vídeo; thumbnail e legenda recusadas
viram aviso. No painel o envio roda numa thread da API (`Publicador`), fora do
worker e da máquina de estados — a run já terminou. O `Publicador` é um só por
API (`app.state.publicador_padrao`), compartilhado com a Agenda de publicação da Mente: criador e Agenda nunca sobem a mesma run em paralelo. Projeto do Google Cloud sem
auditoria deixa o vídeo travado em privado: limite do Google, não do código.
