# Login único do Studio (Google + canal do YouTube)

## Por quê

Hoje o Studio tem três logins que não conversam:

1. **Sessão do Studio** (`Entrar com Google`, cookie `forge_sessao`): cliente web
   (`FORGE_STUDIO_GOOGLE_CLIENT_ID`), escopo `openid profile`. Só identidade.
2. **Vínculo do canal** (`VinculoCanal`: "Vincular canal", "Reconectar YouTube",
   "Habilitar indicadores"): outro cliente OAuth (desktop, `client_secret.json`),
   callback em loopback `127.0.0.1:<porta>`, nova aba, sondagem a cada 1,5 s,
   confirmação de navegador. Token em `<youtube_canais_dir>/vinculos/`, ligado a
   `acesso_canais`. O botão aparece em cinco lugares (cabeçalho, aviso, Publicação,
   Indicadores, Mente) e cada um pede um conjunto diferente de escopos — foi isso
   que fez a reconexão de 2026-12-01 ser recusada (`vincular` não aceita perder
   permissão).
3. **Token legado** (`<youtube_canais_dir>/canais.json` + `<canal>.json`): só a
   CLI (`forge auth youtube`, `forge publicar`) e a sonda de saúde "YouTube" o
   leem. A sonda diz "1 canal vinculado" porque o arquivo existe, mesmo morto.

O criador quer: entrar uma vez, autenticar o canal uma vez, e todo o sistema
(publicação, indicadores, Mente, estudos, experimentos, CLI, Sistema) usar essa
mesma credencial.

## Objetivos

- Um único fluxo de login, numa aba só, sem loopback: "Entrar com Google" e, logo
  em seguida quando preciso, a tela do Google para o canal.
- Uma credencial por (conta, canal), sempre com o conjunto completo de escopos.
- Um único lugar na interface para reconectar: o aviso no cabeçalho.
- CLI e sonda de saúde leem `acesso_canais`, a mesma credencial do painel.

## Não-objetivos

- Não unir identidade e canal num só consentimento. Com conta de marca, o Google
  devolve outra identidade (`sub`) quando o pedido inclui escopo do YouTube, e o
  Studio criaria uma conta nova, órfã dos dados da conta atual.
- Não resolver a expiração de 7 dias do refresh token: é o modo "Teste" do app
  OAuth no Google Cloud. Só o criador muda isso no console.
- Não apagar arquivos do token legado do disco: o código deixa de lê-los.

## Anti-objetivos

- Reconexão que derruba o vínculo que já funcionava.
- Credencial revogada aparecendo como conectada.
- Qualquer página voltando a ter fluxo de login próprio.

## Caminhos considerados

1. **Fluxo único com o cliente web, encadeado ao login (escolhido).** O mesmo
   cliente web do Studio pede os escopos do YouTube num segundo passo, pelo
   mesmo callback já registrado no Google. Uma aba, sem sondagem.
2. Manter o cliente desktop e o loopback, só uniformizando escopos e o lugar do
   botão. Menor, mas mantém dois cliques, a aba extra e a confirmação de
   navegador.
3. Um consentimento só para identidade e canal. Descartado pelo problema da
   conta de marca acima.

## Desenho

### Fluxo

- `GET /api/sessao/google` (identidade) segue igual.
- No callback, depois de criar a sessão: se a conta não tem nenhum canal com
  credencial utilizável e escopos completos, o Studio inicia o passo do canal na
  hora (redireciona para o Google) em vez de voltar ao `retorno`. Com canal
  utilizável, volta ao `retorno` como hoje.
- `GET /api/youtube/google?retorno=...[&canal=UC...]` inicia o passo do canal
  explicitamente (vincular outro canal, ou reconectar `canal`). Exige sessão.
  Redireciona para o host de `studio_public_origin`, como o login faz.
- Passo do canal: authorization code com PKCE, cliente web,
  `access_type=offline`, `prompt=consent`, escopos `ESCOPOS_CANAL` =
  `youtube.upload`, `youtube.force-ssl`, `youtube.readonly`,
  `yt-analytics.readonly`. `redirect_uri` = o callback já registrado
  (`/api/sessao/google/callback`); o tipo da tentativa diz o que fazer com o
  código.
- No callback do passo do canal: troca o código, identifica o canal
  (`channels.list mine=true`), confere escopos concedidos ⊇ `ESCOPOS_CANAL` e
  grava por `AcessoCanais.vincular` (mesmas regras: sessão viva, mesmo canal
  quando `canal` veio, não perde escopo). Volta ao `retorno` com
  `?vinculo=ok` ou `?vinculo=<codigo>`; o painel mostra a mensagem.
- Falha (recusa no Google, canal diferente, escopo negado) nunca toca o vínculo
  anterior e loga `youtube_vinculo_falhou` com o motivo, sem token.

### Tentativas

Migração v16: `tentativas_oidc` ganha `tipo TEXT NOT NULL DEFAULT 'sessao'`
(`sessao` | `canal`), `canal TEXT` (canal esperado na reconexão) e
`verificador TEXT` (PKCE do passo do canal). Mesmo cookie de tentativa, mesmo
prazo (`TENTATIVA`), consumo único. A tentativa do canal guarda o digest da
sessão que a iniciou; o callback recusa se a sessão do cookie for outra.

### Credencial

- O arquivo do token passa a registrar o cliente que o emitiu:
  `{"cliente": "studio", ...}`. A renovação usa o cliente web das `Settings`
  quando `cliente == "studio"`, e o `client_secret.json` desktop quando o campo
  falta (vínculos antigos seguem renovando até a próxima reconexão).
- Uma fábrica `credenciais_google(path, settings)` substitui as construções
  diretas de `GoogleCredentials` fora de `youtube_auth.py`.
- `AcessoCanais.painel()`: `conectado` = credencial utilizável **e**
  escopos gravados ⊇ `ESCOPOS_CANAL`. Vínculo antigo sem Analytics aparece como
  "reconectar" e o aviso do cabeçalho resolve.

### Interface

- `VinculoCanal` (botão + sondagem) sai. Entra um link simples para
  `/api/youtube/google?...` em dois lugares: o aviso do cabeçalho ("Conexão do
  YouTube expirada ou incompleta. Reconectar") e "Gerenciar canais" / tela sem
  canal ("Vincular canal").
- Publicação, Indicadores e Mente trocam o botão por um texto curto: "Reconecte o
  canal pelo aviso no topo da página". O link do Google Cloud para API
  desativada fica.
- O painel lê `?vinculo=` uma vez e mostra o resultado no cabeçalho.

### CLI e saúde

- `forge auth youtube login` passa a dizer que o canal é conectado pelo Studio e
  sai com 1. `forge auth youtube status` lista os vínculos de `acesso_canais`,
  renova cada um (prova o refresh) e diz quais precisam de reconexão.
- `forge publicar` pega a credencial do canal em `acesso_canais` (canal da
  retomada, senão `--canal`, senão o único canal; com mais de um, exige
  `--canal`). Havendo vínculos do mesmo canal em contas diferentes, usa o mais
  recente utilizável.
- Sonda "YouTube": indisponível sem cliente web configurado; degradada sem
  vínculo utilizável; disponível com N canais utilizáveis.

### O que sai

`LoginGoogle`, `ContaYouTube`, as rotas `/api/youtube/login*` e `confirmar`, o
login em loopback de `GoogleCredentials.login`, e o uso de `CanaisYouTube` como
fonte de credencial (CLI, `Publicador` padrão, saúde). `ler_cliente` do desktop
fica só para renovar vínculos antigos.

## Para o construtor decidir

Nomes internos, organização do módulo novo do passo do canal, texto exato das
mensagens de `?vinculo=`, limpeza de sessões vencidas na criação de sessão.

## Verificação

- Testes de API: login sem canal encadeia o passo do canal; com canal não
  encadeia; reconexão de canal com escopos completos substitui a credencial;
  canal diferente é recusado e preserva a anterior; escopo negado é recusado;
  tentativa de outra sessão é recusada; token com `cliente: studio` renova com o
  cliente web; token antigo renova com o desktop; painel marca vínculo sem
  Analytics como desconectado.
- CLI: `publicar` e `auth youtube status` leem `acesso_canais`.
- Ao vivo, no prod: entrar, reconectar pelo cabeçalho e conferir Publicação,
  Indicadores e Mente sem pedido de login próprio.
