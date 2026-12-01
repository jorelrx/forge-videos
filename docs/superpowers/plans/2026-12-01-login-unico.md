# Login único do Studio — plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** um só login (identidade + canal encadeados, cliente web do Studio, sem loopback) e uma só credencial (`acesso_canais`) para painel, Mente, CLI e saúde.

**Architecture:** o callback OIDC já registrado (`/api/sessao/google/callback`) passa a servir dois tipos de tentativa (`sessao`, `canal`). O passo do canal é authorization code + PKCE com o cliente web, gravado por `AcessoCanais.vincular`. A credencial grava `"cliente": "studio"` e renova com o cliente web; vínculo antigo renova com o desktop.

**Tech Stack:** FastAPI, SQLite (migração v16), httpx, Next/React (vitest).

**Spec:** `docs/superpowers/specs/2026-12-01-login-unico-design.md`

## Global Constraints

- `ESCOPOS_CANAL` = `youtube.upload`, `youtube.force-ssl`, `youtube.readonly`, `yt-analytics.readonly` (prefixo `https://www.googleapis.com/auth/`), sempre todos.
- `redirect_uri` do passo do canal = `studio_public_origin + "/api/sessao/google/callback"`; `access_type=offline`, `prompt=consent`, PKCE S256.
- Mesmo cookie `forge_tentativa` (path do callback), prazo `TENTATIVA`, consumo único.
- Falha do passo do canal nunca toca o vínculo anterior; log `youtube_vinculo_falhou` com `motivo`, nunca token ou código.
- Nenhum `GoogleCredentials(` fora de `youtube_auth.py`: tudo por `credenciais_google(path, settings)`.
- Arquivos do token legado não são apagados; só deixam de ser lidos.
- Logs por `structlog`, chave=valor; nomes em português como no arquivo vizinho.

## Review Focus

- Retorno com query (`/canais/X?aba=y`) recebe `vinculo=` com `&`, não um segundo `?`.
- Callback do canal com cookie de sessão de outra pessoa (ou sessão saída no meio) é recusado e não grava nada.
- Google devolve escopos parciais (usuário desmarca Analytics): recusa `escopo`, vínculo anterior intacto.
- Vínculo antigo sem campo `cliente` continua renovando pelo `client_secret.json`; vínculo `studio` sem cliente web configurado falha com `YouTubeAuthError`, não `AttributeError`.
- Login de quem já tem canal utilizável não encadeia (não pede consentimento do YouTube a cada login).

---

### Task 1: Credencial com cliente de origem e escopos completos

**Files:**
- Modify: `src/forge/services/youtube_auth.py`, `src/forge/repositories/acesso_canais.py`, `src/forge/services/catalogo_canal.py`
- Test: `tests/services/test_youtube_auth.py`, `tests/api/test_acesso_canais.py`

**Interfaces — Produces:**
- `ESCOPOS_CANAL: tuple[str, ...]` em `youtube_auth`.
- `cliente_web(settings) -> ClienteOAuth | None` (id e segredo do Studio, `None` se faltar um).
- `GoogleCredentials(token_path, client_secrets_path, *, client=None, cliente_web: ClienteOAuth | None = None)`; `access_token` usa `cliente_web` quando `store["cliente"] == "studio"` (ausente: `YouTubeAuthError`), senão `ler_cliente(client_secrets_path)`.
- `credenciais_google(path, settings) -> GoogleCredentials`.
- `gravar_token(path, tokens: dict, escopos_pedidos) -> None`: normaliza (`expires_in`→`expires_at`, `scope` padrão) e grava `{"cliente": "studio", "tokens": ..., "ultimo_login": ...}` atômico.
- Sai `GoogleCredentials.login` e `validar_callback` (e seus testes de loopback).
- `AcessoCanais.painel()["canais"][i]["conectado"]` = credencial utilizável **e** `ESCOPOS_CANAL ⊆ escopos` da linha.

- [ ] Testes: `test_token_studio_renova_com_cliente_web` (POST de refresh leva o `client_id` web), `test_token_antigo_renova_com_cliente_desktop`, `test_token_studio_sem_cliente_web_pede_reconexao`, `test_gravar_token_marca_cliente_studio`; em `test_acesso_canais.py`, `test_vinculo_sem_analytics_aparece_desconectado`.
- [ ] Rodar, ver falhar; implementar; rodar `uv run pytest tests/services/test_youtube_auth.py tests/api/test_acesso_canais.py`.
- [ ] Commit `feat(youtube): credencial registra o cliente que a emitiu`.

### Task 2: Tentativas de canal (migração v16)

**Files:**
- Modify: `src/forge/repositories/migrations.py` (v16, `LATEST_SCHEMA_VERSION = 16`), `src/forge/services/sessao_studio.py`
- Test: `tests/api/test_sessao_studio.py`, teste de migração existente se fixar versão

**Interfaces — Produces:**
- `tentativas_oidc` + colunas `tipo TEXT NOT NULL DEFAULT 'sessao'`, `canal TEXT`, `verificador TEXT`, `sessao TEXT`.
- `SessaoStudio.tentar_canal(retorno, sessao_digest, canal: str | None) -> tuple[state, navegador, verificador]`.
- `SessaoStudio.consumir(state, navegador) -> Row | None` com `tipo, nonce, retorno, canal, verificador, sessao`.
- `SessaoStudio.criar` apaga sessões vencidas há mais de 1 dia (limpeza).

- [ ] Teste `test_tentativa_de_canal_guarda_sessao_e_verificador` (consumo único, campos devolvidos).
- [ ] Implementar, rodar `uv run pytest tests/api/test_sessao_studio.py tests/repositories`.
- [ ] Commit `feat(sessao): tentativa de vínculo de canal no mesmo callback`.

### Task 3: Passo do canal na API e remoção do loopback

**Files:**
- Create: `src/forge/services/vinculo_google.py`
- Modify: `src/forge/api/routes/sessao.py`, `src/forge/api/routes/youtube.py`, `src/forge/api/app.py`, `src/forge/api/routes/publication.py`, `src/forge/services/publicacao.py`, `src/forge/services/youtube_canais.py` (fica só `Canal` + `canal_de(info) -> Canal`, com a validação de id)
- Test: `tests/api/test_youtube_conta.py` (reescrito), `tests/api/test_acesso_canais.py`, `tests/services/test_youtube_canais.py` (só validação de id)

**Interfaces — Produces:**
- `VinculoGoogle(settings)`: `url(callback, state, challenge) -> str`; `trocar(callback, code, verificador) -> dict` (tokens crus, exige `access_token` e `refresh_token`); `identificar(access_token) -> dict` (`YouTubeClient.meu_canal`). `ApiServices.youtube` vira `vinculo: Any = None`; `app.state.vinculo = resolved.vinculo or VinculoGoogle(settings)`.
- `GET /api/youtube/google?retorno=&canal=`: exige sessão; `canal` passa por `exigir_canal`; mesmo redirecionamento de host do login; cria tentativa `canal` e redireciona ao Google.
- Callback: tentativa `sessao` cria sessão e, se `AcessoCanais(...).painel()` não tem canal `conectado`, inicia o passo do canal na hora; tentativa `canal` exige `digest(cookie forge_sessao) == tentativa.sessao`, troca código, grava token temporário em `<canais_dir>/vinculos/.tmp-*`, identifica, confere `canal` esperado e `ESCOPOS_CANAL`, chama `vincular`, redireciona a `retorno` + `vinculo=ok|recusado|escopo|canal_diferente|falhou`.
- Saem `LoginGoogle`, `ContaYouTube`, `EstadoLogin`, `ClienteAusente`, `CanaisYouTube`, rotas `/api/youtube/login*`, `app.state.tentativas_youtube`, `conta_youtube`. `Publicador(settings, canais=None)` sem padrão legado; `_publicador` não passa `canais`.

- [ ] Testes (fake de `VinculoGoogle`, fake de OIDC de `test_sessao_studio.py`): `test_login_sem_canal_encadeia_passo_do_canal`, `test_login_com_canal_volta_ao_retorno`, `test_reconexao_substitui_credencial`, `test_canal_diferente_preserva_anterior`, `test_escopo_negado_recusado`, `test_tentativa_de_outra_sessao_recusada`, `test_recusa_no_google_volta_com_vinculo_recusado`, `test_retorno_com_query_recebe_vinculo`; manter isolamento entre contas e desconexão de `test_acesso_canais.py`.
- [ ] Implementar; `uv run pytest tests/api tests/services/test_publicacao*.py tests/services/test_youtube_canais.py`.
- [ ] Commit `feat(youtube): vínculo do canal pelo cliente web, sem loopback`.

### Task 4: CLI e sonda de saúde leem `acesso_canais`

**Files:**
- Modify: `src/forge/repositories/acesso_canais.py`, `src/forge/cli.py`, `src/forge/services/saude.py`
- Test: `tests/test_cli_publicar.py`, `tests/services/test_saude.py`

**Interfaces — Produces:**
- `vinculos_da_instalacao(db, settings) -> list[Vinculo]` (`Vinculo(canal_id, titulo, credencial: Path, conectado: bool)`), um por canal: entre contas, o utilizável com arquivo mais recente (mtime).
- `forge auth youtube login`: imprime que o canal é conectado pelo Studio (`Entrar com Google`), sai 1. `status`: lista vínculos, renova cada utilizável, marca `[reconectar no Studio]` os outros; sai 1 se nenhum.
- `forge publicar`: canal da retomada, senão `--canal`, senão o único vínculo; com mais de um sem `--canal`, erro pedindo `--canal`.
- Sonda: sem `cliente_web` UNAVAILABLE `Cliente web do Studio não configurado`; sem banco ou sem vínculo conectado DEGRADED `Nenhum canal conectado`; senão AVAILABLE `1 canal conectado` / `N canais conectados`.

- [ ] Testes CLI e saúde com banco temporário e token `studio`; implementar; rodar.
- [ ] Commit `feat(cli): publicar e status usam o vínculo do Studio`.

### Task 5: Painel com um só ponto de reconexão

**Files:**
- Create: `web/components/link-vinculo.tsx` (+ `.test.tsx`), `web/lib/vinculo.ts` (`mensagemVinculo(codigo)`, `hrefVinculo(retorno, canal?)`, `semVinculo(url)`)
- Modify: `web/components/sessao-studio.tsx`, `publication.tsx`, `leitura-insights.tsx`, `mente-visao-geral.tsx`, `web/lib/contracts.ts`
- Delete: `web/components/vinculo-canal.tsx`, `vinculo-canal.test.tsx`

- [ ] Aviso: `Conexão do YouTube expirada ou incompleta.` + link `Reconectar`; Gerenciar canais e tela sem canal: link `Vincular canal`. Publicação, Indicadores e Mente: `Reconecte o canal pelo aviso no topo da página.` (link do Google Cloud para API desativada fica).
- [ ] `SessaoStudio` lê `?vinculo=` uma vez, mostra em `app-alert`/`status`, remove o parâmetro com `history.replaceState`.
- [ ] `npm --prefix web test -- --run` e `npx --prefix web tsc --noEmit -p web`.
- [ ] Commit `feat(web): reconexão do canal só pelo aviso do cabeçalho`.

### Task 6: Documentação e suite

- [ ] CLAUDE.md: seção de Publicação (login pelo Studio, cliente web, `ESCOPOS_CANAL`, sem loopback, CLI pelo `acesso_canais`).
- [ ] `uv run pytest` completo e testes web verdes.
- [ ] Commit `docs: login único no CLAUDE.md`.
