# Mente — Fase 3: Quadro de indicações — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Toda run longa da Mente nasce de uma indicação de pauta gravada no banco (de estudo, de análise, da reserva do acervo ou do criador), com evidência, verificação no acervo e veredicto do juiz guardados; o Estudos e o Analista indicam, o Produtor consome, e o criador vê e descarta as pautas na página da Mente.

**Architecture:** Uma tabela nova (v24) guarda a indicação e o estado dela. `verificar_tema` ganha um modo "indicar" (o juiz confere só o assunto e rotula eixo e família; rodízio e família não recusam, nem tiram passagem de autor travado) e pode reverificar uma indicação existente. A ferramenta nova `indicar_pauta` grava a indicação a partir da verificação desta execução. `gerar_video` passa a consumir uma indicação: fora da transação confere a validade da verificação (7 dias) e rejulga a novidade quando ela foi julgada em outra execução; dentro da transação confere que ela segue `aberta`, aplica o filtro de autor travado às passagens gravadas, o rodízio, a família e os limites, cria a run e marca a indicação `usada`. A reserva e a conversa geram por uma indicação implícita, criada pelo próprio `gerar_video`; o pedido com tema tem uma indicação `criador` própria, que fecha `reprovada` em qualquer recusa da pauta.

**Tech Stack:** Python 3.13, pydantic v2, SQLite (`Database`, migrações em `repositories/migrations.py`), FastAPI, pytest; painel Next.js + vitest.

**Spec:** [docs/superpowers/specs/2026-12-07-mente-agentes-variedade-design.md](../specs/2026-12-07-mente-agentes-variedade-design.md), seção "Fase 3: Quadro de indicações". Depende das Fases 1 e 2 ([2026-12-07-mente-fase1-variedade.md](2026-12-07-mente-fase1-variedade.md), [2026-12-07-mente-fase2-agentes.md](2026-12-07-mente-fase2-agentes.md)), já na branch `feat/mente-variedade` (HEAD `ba2cd4c`).

## Global Constraints

- Prefixo `mente_canal` em tabelas, módulos e variáveis novos.
- A Fase 2 ocupa a v23; a migração desta fase é a **v24** (`LATEST_SCHEMA_VERSION = 24`, `_upgrade_v23_to_v24`), uma só.
- Estados da indicação, exatamente: `aberta`, `usada`, `reprovada`, `descartada`, `vencida`. Origens, exatamente: `estudo`, `analise`, `reserva_acervo`, `criador` (`OrigemPauta` da Fase 1).
- Rodízio (eixo, autor) e família **nunca** reprovam indicação: travada, ela continua `aberta` e só sai da lista do Produtor. Só o mesmo assunto (`tema_parecido`) e o acervo que não sustenta reprovam. Exceção da spec: a indicação do pedido com tema fecha `reprovada` em qualquer recusa da pauta.
- Valores da spec: verificação gravada vale **7 dias** (`FORGE_MENTE_CANAL_VALIDADE_VERIFICACAO_DIAS`), indicação aberta vence com **30 dias** (`FORGE_MENTE_CANAL_VALIDADE_INDICACAO_DIAS`), teto de **3** indicações criadas por rodada (`FORGE_MENTE_CANAL_MAX_INDICACOES_RODADA`) e de **20** abertas por canal (`FORGE_MENTE_CANAL_MAX_INDICACOES_ABERTAS`).
- Chamada de modelo (juiz de novidade, rotulador) **nunca** dentro de `db.transaction(...)`; toda regra de limite, rodízio e o estado da indicação são conferidos na transação que cria a run.
- Nenhuma regra nova toca run sem a marca `mente_canal`. Short derivado não passa por indicação.
- `indicacao_id` vai **dentro** de `config_snapshot["variedade"]` (já retirada inteira por `CHAVES_DA_MENTE`, [executors/preparacao.py:62](../../../src/forge/executors/preparacao.py); `RunSnapshot` lê `variedade` por `dict.get`, sem validação estrita). Nenhuma chave nova no topo do snapshot.
- Testes sem rede, modelo e acervo falsos (`Falsos` de `tests/services/test_mente_canal_plano.py`, `ModeloRoteirizado`); efeitos externos por `ExecutoresMente`.
- Logs com `structlog`, chave=valor, sem f-string; nomes de domínio e logs em português.
- Subir em produção exige o prod parado para a v24; é decisão do criador.

## Decisões deste plano (a spec deixou ao construtor)

- **Tabela** `mente_canal_indicacoes` (v24): `id TEXT PK` (`uuid4().hex`), `canal_id`, `origem` (CHECK nas quatro), `estado` (CHECK nos cinco), `tema` (1 a 200), `tema_chave` (`tema.strip().casefold()`, a mesma normalização de `_verificados`), `titulo`, `promessa`, `angulo` (texto, padrão `''`), `eixo`, `familia`, `evidencia_json` (padrão `'{}'`), `verificacao_json`, `verificada_em`, `novidade_json`, `julgada_em`, `sessao_id` e `agente` (tipo da sessão que indicou), `pedido_sessao_id`, `run_id`, `motivo_codigo`, `motivo`, `decidida_por`, `criada_em`, `atualizada_em`, `fechada_em`. Índices: `(canal_id, estado, criada_em)`; único parcial `(canal_id, tema_chave) WHERE estado='aberta' AND pedido_sessao_id IS NULL` (um tema aberto uma vez só); único parcial `(pedido_sessao_id) WHERE pedido_sessao_id IS NOT NULL`; único parcial `(run_id) WHERE run_id IS NOT NULL`.
- **Forma gravada.** `verificacao_json` = `{"consultas", "livros": [{"book_id", "titulo"}], "autores": {nome: n}, "autores_principais", "passagens": [Passagem.model_dump()], "verificada_em"}`, sempre com **todas** as passagens que o juiz de relevância aprovou (sem o filtro de autor travado: ele é do momento). `novidade_json` = `{"julgada", "motivo", "mesmo_assunto_de", "julgada_em", "sessao_id"}`. `evidencia_json` = `{"licoes": [int], "videos": [str], "dado_canal": {video_id, medida, periodo, amostra, valor} | null, "ideia_board": {"id", "titulo"} | null, "demanda": <resumo da demanda da verificação> | null, "pedido": texto | null, "conversa": sessao_id | null}`.
- **Persistência da verificação entre execuções** sem mexer em `_verificados`: o registro por execução continua o portão de `indicar_pauta` e da indicação implícita; a indicação guarda a própria cópia da verificação. "Julgada nesta execução" é `PlanoMente._indicacoes_julgadas` (ids, por instância, como `_verificados`), não o `sessao_id`: a conversa reaberta é a mesma sessão em outra instância.
- **Modo de `verificar_tema`:** `VerificarTema.finalidade: Literal["gerar", "indicar"] = "gerar"`. Em sessão `estudos` ou `analista` o modo é sempre `indicar` (`TIPOS_QUE_INDICAM`), seja qual for a entrada. Em `indicar`: juiz de novidade antes do acervo (só `tema_parecido` recusa), sem recusa de eixo nem de família, sem tirar passagem de autor travado, sustentado = aprovadas pelo juiz de relevância `>= research_min_sources`; a saída `variedade` traz `liberada`/`trava` só como informação do momento e `modo: "indicar"`. Em `gerar` tudo segue como na Fase 1.
- **Reverificar uma indicação:** `VerificarTema.indicacao_id: IdIndicacao | None = None`. A indicação tem de estar `aberta` no canal (`indicacao_indisponivel`) e não pode ser do pedido de outra sessão (`indicacao_do_pedido`); se já foi verificada, o tema tem de ser o mesmo (`tema_diferente_da_indicacao`); se nunca foi (só a do pedido), adota tema, título e promessa da entrada. Desfechos: aprovadas `>= minimo` atualiza verificação, novidade, eixo e família; aprovadas `< minimo` fecha `reprovada`/`nao_sustentado`; `tema_parecido` fecha `reprovada`/`tema_parecido`; trava de rodízio ou família mantém `aberta`. Com a Mente pausada, `verificar_tema` com `indicacao_id` é recusado `mente_pausada` (`ESCRITA_SE`).
- **Mesmo assunto na entrada fica gravado:** em sessão `estudos`/`analista`, `tema_parecido` em `verificar_tema` grava uma indicação `reprovada` (origem do agente, evidência vazia, `motivo_codigo='tema_parecido'`). Em qualquer sessão, `verificar_tema` e `indicar_pauta` recusam `tema_parecido` **sem chamar o juiz** quando já há indicação `reprovada` por `tema_parecido` com o mesmo `tema_chave`; `indicacao_descartada` quando há uma `descartada` (descartada não volta). O pedido do criador pula as duas checagens.
- **Ferramenta nova `indicar_pauta`** (entrada `IndicarPauta`: `tema`, `titulo`, `promessa`, `angulo` até 500, `origem`, `licoes` até 10, `videos` até 10 ids de 11 caracteres, `dado_canal`, `ideia_board`). Usa o veredicto que `verificar_tema` guardou nesta execução (nenhuma chamada nova ao juiz). Origem por tipo de sessão (`origem_nao_permitida`): estudos → `estudo`; analista → `analise`; produtor e pedido → `reserva_acervo`, `criador`; conversa e sem tipo → as quatro. Evidência por origem (`evidencia_obrigatoria`): `estudo` exige lição ou vídeo estudado; `analise` exige `dado_canal`; `criador` exige `ideia_board` (guardada no Board do dono, `ideia_desconhecida`), menos na conversa, onde a evidência é a própria conversa; `reserva_acervo` não exige nada além dos livros da verificação.
- **Tetos só para `estudo` e `analise`** (`ORIGENS_COM_TETO`): `limite_indicacoes_rodada` (3 por instância de `PlanoMente`) e `limite_indicacoes_abertas` (20 abertas dessas origens no canal, contadas na transação que insere). `reserva_acervo` e `criador` nunca são barradas por teto: um quadro cheio de indicações travadas não pode tirar o vídeo do dia.
- **Ferramenta nova `listar_indicacoes`** (leitura, sem cota; entrada `liberadas: bool = True`, `limite` 1 a 20, padrão 10). Lê só o banco e o histórico **sem rotular** (nada de modelo). Lista abertas verificadas, fora as do pedido, da mais nova à mais antiga; com `liberadas`, só as que passam nas travas de agora; sempre diz `abertas` e `travadas`. JSON abaixo de `LIMITE_JSON_INDICACOES = 7000`, descartando as mais antigas (`cortadas`).
- **Trava de uma indicação** (`trava_da_indicacao`, usada pela lista, pela tela e pela transação): sementes = passagens gravadas sem as de autores todos travados (`sem_autores_travados`, o filtro R9 da Fase 1, extraído para o domínio); sementes `< research_min_sources` → `autor_repetido`; senão `conferir_travas(eixo, contar_autores(sementes), familia)`.
- **Entrada de `gerar_video`:** `NovaPautaMente` ganha `indicacao_id: IdIndicacao | None = None`; `origem` vira opcional; um dos dois é obrigatório (validação). Com `indicacao_id`, a origem é a da indicação e `origem` é ignorada. Sem ele (**compatibilidade**), `gerar_video` cria uma indicação implícita a partir de `_verificados` desta execução, nesta ordem: sem registro do tema, `tema_nao_verificado` (como hoje, antes de olhar a origem); depois a origem: só `reserva_acervo` em qualquer sessão, e `criador` só na conversa e sem tipo; `estudo`/`analise` sem indicação é `indicacao_obrigatoria`. Se já existe indicação aberta com o mesmo tema, a implícita usa essa (e a origem dela). A implícita recusada depois (rodízio na transação) fica `aberta`, como qualquer indicação travada. A conversa segue gerando como antes, com `origem` `reserva_acervo` ou `criador`.
- **`gerar_video` fora da transação:** indicação no canal, `aberta`, não vencida (vencida fecha `vencida` e recusa `indicacao_indisponivel`), tema igual (`tema_diferente_da_indicacao`), e uma verificação: o registro desta execução em `_verificados` do mesmo tema (gravado na indicação), ou a gravada há menos de 7 dias (`verificacao_vencida`); indicação **nunca verificada** (só a do pedido) recusa `tema_nao_verificado`. **Rejulgamento** só quando não há registro do tema em `_verificados` desta execução (registro com juiz que falhou não é rejulgado: vale a regra da Fase 1): o juiz roda com `_historico_rotulado()` (o longo do criador ainda sem família ganha rótulo antes, fora da transação), conta em `_julgamentos` (estourado, `limite_julgamentos`); `tema_parecido` fecha `reprovada` e recusa; veredicto novo atualiza eixo e família; juiz que falha segue com o eixo e a família gravados. `novidade: "julgada"` só quando o juiz respondeu nesta execução (na verificação ou no rejulgamento); senão `"nao_julgada"`.
- **`gerar_video` na transação:** relê a indicação (`aberta` e não vencida, senão `indicacao_indisponivel`), pedido único, limites, `trava_da_indicacao` com o histórico da conexão, cria a run, `marcar_usada` (condicional a `aberta`), família da run, aplicação `{"tipo": "video", "run_id", "sessao_id", "indicacao_id", "em"}` nas lições de `e.licoes` ∪ `evidencia.licoes`. Snapshot `variedade` ganha `indicacao_id`; `origem` é a da indicação; `passagens` e `autores` são as sementes.
- **Pedido com tema:** `_executar` cria, antes das ferramentas, a indicação `criador` do pedido (`pedido_sessao_id` = a sessão, `tema` = texto do criador cortado em 200, evidência `pedido`, sem verificação) e o contexto `pedido` ganha `indicacao_id`. Nessa sessão `verificar_tema` sem `indicacao_id` mira a indicação do pedido enquanto ela estiver `aberta`; `gerar_video` sem `indicacao_id` usa a do pedido e com outra recusa `indicacao_do_pedido`; `indicar_pauta` com `criador` recusa `indicacao_do_pedido`. Recusa da pauta (`RECUSAS_QUE_FECHAM_O_PEDIDO`: `tema_parecido`, `familia_repetida`, `eixo_repetido`, `autor_repetido`, `nao_sustentado`, `limite_semanal_geracoes`, `sem_acesso`) fecha `reprovada` na hora; recusa de forma ou de ordem (`fluxo_desconhecido`, `licao_desconhecida`, `tema_diferente_da_indicacao`, `tema_nao_verificado` de um `gerar_video` chamado antes da verificação) deixa tentar de novo. No fim da sessão, qualquer desfecho, a indicação ainda `aberta` fecha `reprovada` com o código da última recusa do vídeo ou `pedido_sem_video`. Pedido sem tema não cria indicação: escolhe do quadro.
- **Varredura** (`PlanoMente.manter_quadro`): abertas com `criada_em` há 30 dias ou mais viram `vencida`; abertas de pedido cuja sessão não está `na_fila`/`em_andamento` viram `reprovada`/`pedido_encerrado`. Roda no início de toda sessão (falha vira log `mente_canal_quadro_falhou`) e na rota de listagem. A lista e a transação também conferem a idade, então nada vencido é usado entre uma varredura e outra.
- **Fim de sessão do Estudos e do Analista não muda:** indicar é opcional; as regras de término da Fase 2 (fatia, relatório) ficam. Para caber o trabalho novo, `TETOS_PADRAO` sobe: estudos 30 / 180 000 / 0,75 e analista 25 / 160 000 / 0,80 (dia comum US$ 2,60, dia do Experimentos US$ 3,10, abaixo dos US$ 5,00 do teto diário). O prompt do Analista manda emitir o relatório mesmo sem ter indicado.
- **Ferramentas por agente:** estudos e analista ganham `catalogo_acervo`, `verificar_tema`, `indicar_pauta`, `listar_indicacoes`; o analista ganha também `pesquisar_demanda` e `ler_comentarios` (o público pediu: comentários do próprio canal, demanda). `PEDIDO_VIDEO` (e com ele o produtor) ganha `listar_indicacoes` e `indicar_pauta`. `indicar_pauta` entra em `ESCRITA`. Bloco de contexto novo `indicacoes`: produtor e pedido com `liberadas=True`; estudos e analista com `liberadas=False, limite=20` (para não indicar de novo o que já está no quadro).
- **Códigos novos** em `CAUSAS_DA_FALTA_DE_VIDEO`: `verificacao_vencida`, `indicacao_indisponivel`, `indicacao_obrigatoria`, `indicacao_do_pedido`, `tema_diferente_da_indicacao`.
- **Descartar** (só o criador): `POST /api/canais/{canal}/mente/indicacoes/{id}/descartar` com `{motivo?}` (até 500), só de `aberta`; grava `decidida_por` e o evento `indicacao_descartada` (`AcaoEvento` novo, `detalhe` = id) na mesma transação. Não vira marco da linha do tempo (`TIPOS` fica como está).
- **Onde fica a lista:** vista nova "Pautas indicadas" na aba Estudos (`Vista = "pautas"`), fora do estado vazio dos estudos (como a vista Demanda). Rotas em `api/routes/mente_canal_plano.py`, junto das decisões.
- **"Por que este vídeo":** com `variedade.indicacao_id`, o bloco `indicacao` vem da tabela (quem indicou, evidência resolvida, verificação, juiz), e `acervo` e `licoes` caem para a indicação quando a sessão que gerou não tem o passo `verificar_tema` (indicação de outra execução). Run sem `indicacao_id` segue o caminho de hoje.

## Review Focus

1. **Quadro cheio de indicações de estudo, todas travadas pela família:** o Produtor ainda gera pela reserva (`reserva_acervo` fora dos tetos) e o vídeo do dia sai. Testes na Task 4 (`test_reserva_passa_com_quadro_cheio`) e na Task 6 (`test_gerar_pela_reserva_com_quadro_cheio`).
2. **O criador descarta a indicação enquanto o Produtor gera:** a transação vê `descartada`, recusa `indicacao_indisponivel` e não cria run nem aprovação. Teste na Task 6 (`test_descarte_entre_a_conferencia_e_a_transacao`).
3. **Pedido com tema recusado pela família e a Mente tenta outro tema:** a indicação do pedido fica `reprovada` com `familia_repetida`, `gerar_video` com outra indicação recusa `indicacao_do_pedido`, e nada do pedido fica `aberto` no quadro. Teste na Task 7.
4. **Indicação verificada antes de o autor dela travar:** fica `aberta`, sai da lista do Produtor com `autor_repetido`, e volta quando a janela libera; a run nunca semeia a pesquisa com passagem de autor travado. Testes nas Tasks 5 e 6.
5. **O Produtor gera pela reserva um tema que o Estudos já tinha indicado com o mesmo texto:** a indicação implícita usa a aberta existente (origem `estudo`), sem erro de índice nem duplicata. Teste na Task 6 (`test_implicita_usa_a_aberta_do_mesmo_tema`).

---

### Task 1: Domínio das indicações e configuração

**Files:**
- Create: `src/forge/domain/mente_canal_indicacoes.py`
- Modify: `src/forge/infrastructure/config.py` (bloco `mente_canal_*`, perto de `mente_canal_reserva_livros`), `src/forge/domain/mente_canal.py` (`AcaoEvento`)
- Test: `tests/domain/test_mente_canal_indicacoes.py`

**Interfaces:**
- Produces (puro, sem I/O):
  - `EstadoIndicacao = Literal["aberta", "usada", "reprovada", "descartada", "vencida"]`; `FinalidadeVerificacao = Literal["gerar", "indicar"]`.
  - `IdIndicacao = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]`; `VideoId` (`^[A-Za-z0-9_-]{11}$`).
  - `chave_do_tema(tema: str) -> str` (`strip().casefold()`; `PlanoMente._normalizar` passa a delegar a ela).
  - `TIPOS_QUE_INDICAM = frozenset({"estudos", "analista"})`; `ORIGEM_DO_AGENTE: dict[str, OrigemPauta] = {"estudos": "estudo", "analista": "analise"}`; `ORIGENS_COM_TETO = frozenset({"estudo", "analise"})`.
  - `origens_da_sessao(tipo: str | None) -> frozenset[OrigemPauta]` e `origens_implicitas(tipo: str | None) -> frozenset[OrigemPauta]` (Decisões).
  - `RECUSAS_QUE_FECHAM_O_PEDIDO: frozenset[str]` (Decisões).
  - `class DadoCanal(BaseModel)` (`extra="forbid"`): `video_id: VideoId | None = None`, `medida` (1 a 80), `periodo` (1 a 40), `amostra: int` (1 a 100 000), `valor: str = ""` (até 80).
  - `class IndicarPauta(BaseModel)` (`extra="forbid"`): campos das Decisões; `tema` como em `VerificarTema`; `titulo: Curto = ""`, `promessa: Texto = ""`.
  - `evidencia_faltante(e: IndicarPauta, *, tipo_sessao: str | None) -> bool`.
  - `sem_autores_travados(passagens: Sequence[P], travados: Collection[str]) -> tuple[list[P], int]` (`P` tem `.authors`; sai só a passagem com autores não vazios e todos travados; devolve as que ficam e quantas saíram).
  - `contar_autores(passagens) -> dict[str, int]` (nomes aparados, vazios fora).
  - `dentro_do_prazo(desde: datetime | None, agora: datetime, dias: int) -> bool` (`None` é falso; `agora - desde < timedelta(days=dias)`).
  - `LIMITE_JSON_INDICACOES = 7000`.
  - `Settings`: `mente_canal_validade_verificacao_dias: int = Field(7, ge=1)`, `mente_canal_validade_indicacao_dias: int = Field(30, ge=1)`, `mente_canal_max_indicacoes_rodada: int = Field(3, ge=0)`, `mente_canal_max_indicacoes_abertas: int = Field(20, ge=0)`.
  - `AcaoEvento` ganha `"indicacao_descartada"`.

- [ ] **Step 1: Write the failing tests**

```python
def test_origens_por_sessao():
    assert origens_da_sessao("estudos") == {"estudo"} and origens_da_sessao("analista") == {"analise"}
    assert origens_da_sessao("produtor") == origens_da_sessao("pedido_video") == {"reserva_acervo", "criador"}
    assert origens_da_sessao("conversa") == origens_da_sessao(None) == {"estudo", "analise", "reserva_acervo", "criador"}
    assert origens_implicitas("produtor") == {"reserva_acervo"}
    assert origens_implicitas("conversa") == {"reserva_acervo", "criador"}

def test_evidencia_por_origem():
    base = dict(tema="Tema", origem="estudo")
    assert evidencia_faltante(IndicarPauta(**base), tipo_sessao="estudos")
    assert not evidencia_faltante(IndicarPauta(**base, licoes=[1]), tipo_sessao="estudos")
    assert not evidencia_faltante(IndicarPauta(**base, videos=["abcdefghijk"]), tipo_sessao="estudos")
    assert evidencia_faltante(IndicarPauta(tema="T", origem="analise"), tipo_sessao="analista")
    dado = DadoCanal(medida="views D+7", periodo="28 dias", amostra=12)
    assert not evidencia_faltante(IndicarPauta(tema="T", origem="analise", dado_canal=dado), tipo_sessao="analista")
    assert evidencia_faltante(IndicarPauta(tema="T", origem="criador"), tipo_sessao="produtor")
    assert not evidencia_faltante(IndicarPauta(tema="T", origem="criador"), tipo_sessao="conversa")
    assert not evidencia_faltante(IndicarPauta(tema="T", origem="reserva_acervo"), tipo_sessao="produtor")

def test_sem_autores_travados_mantem_sem_autor_e_coautoria():
    p = [SimpleNamespace(authors=["A"]), SimpleNamespace(authors=[]), SimpleNamespace(authors=["A", "B"])]
    ficam, sairam = sem_autores_travados(p, {"A"})
    assert ficam == p[1:] and sairam == 1
    assert contar_autores(ficam) == {"A": 1, "B": 1}

def test_dentro_do_prazo():
    agora = datetime(2026, 12, 7, tzinfo=UTC)
    assert dentro_do_prazo(agora - timedelta(days=6, hours=23), agora, 7)
    assert not dentro_do_prazo(agora - timedelta(days=7), agora, 7)
    assert not dentro_do_prazo(None, agora, 7)

def test_entrada_de_indicacao_valida():
    with pytest.raises(ValidationError):
        IndicarPauta(tema="x" * 201, origem="estudo")
    with pytest.raises(ValidationError):
        IndicarPauta(tema="T", origem="estudo", videos=["curto"])
    with pytest.raises(ValidationError):
        IndicarPauta(tema="T", origem="palpite")

def test_settings_padroes_das_indicacoes():
    s = Settings(_env_file=None)
    assert (s.mente_canal_validade_verificacao_dias, s.mente_canal_validade_indicacao_dias,
            s.mente_canal_max_indicacoes_rodada, s.mente_canal_max_indicacoes_abertas) == (7, 30, 3, 20)

def test_chave_do_tema():
    assert chave_do_tema("  Recusar Convite ") == "recusar convite"
    assert "indicacao_descartada" in get_args(AcaoEvento)
```

- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/domain/test_mente_canal_indicacoes.py -v` → FAIL (`ModuleNotFoundError`).
- [ ] **Step 3: Implement** o módulo e os campos de `Settings`, com um comentário de uma linha no grupo ("quadro de indicações: validade e tetos").
- [ ] **Step 4: Run to verify they pass** — mesmo comando → PASS; `uv run pytest tests/domain -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): dominio do quadro de indicacoes e configuracao"`.

---

### Task 2: Migração v24 e repositório das indicações

**Files:**
- Create: `src/forge/repositories/mente_canal_indicacoes.py`
- Modify: `src/forge/repositories/migrations.py` (v24)
- Test: `tests/repositories/test_mente_canal_indicacoes.py` (novo), `tests/repositories/test_migrations.py`

**Interfaces:**
- Consumes: `EstadoIndicacao`, `chave_do_tema` (Task 1); `MenteRepository._evento` e `_instante` de `repositories/mente_canal.py`.
- Produces:
  - v24: a tabela e os quatro índices das Decisões.
  - `class IndicacaoDuplicada(Exception)` com `existente: str`; `class IndicacaoNaoAberta(Exception)`.
  - `IndicacoesRepository(db)`, todos com `conn: sqlite3.Connection | None = None` onde dito (com `conn`, usa a transação de quem chama):
    - `criar(canal, *, origem, tema, titulo="", promessa="", angulo="", evidencia: dict, verificacao: dict | None, novidade: dict | None, eixo: str | None, familia: str | None, sessao_id: str | None, agente: str | None, pedido_sessao_id: str | None = None, estado: Literal["aberta", "reprovada"] = "aberta", motivo_codigo: str | None = None, motivo: str | None = None, agora: datetime, conn=None) -> str` (grava `tema_chave`, `verificada_em`/`julgada_em` tirados dos dicts; violação do índice de tema aberto levanta `IndicacaoDuplicada` com o id da aberta).
    - `obter(canal, indicacao_id, *, conn=None) -> dict | None` (colunas, com `evidencia`, `verificacao`, `novidade` já decodificados; JSON ilegível vira `{}`/`None` e log `mente_canal_indicacao_ilegivel`).
    - `do_pedido(sessao_id) -> dict | None`; `por_tema(canal, tema_chave, *, estados: Collection[str], conn=None) -> dict | None` (a mais recente).
    - `listar(canal, *, estados: Collection[str] | None = None, limite: int = 50) -> list[dict]` e `abertas(canal, *, conn=None) -> list[dict]` (mais nova primeiro).
    - `contar_abertas(canal, origens: Collection[str], *, conn) -> int` (sem as do pedido).
    - `atualizar_verificacao(canal, indicacao_id, *, tema, titulo, promessa, eixo, familia, verificacao: dict, novidade: dict | None, agora) -> bool` e `atualizar_novidade(canal, indicacao_id, *, eixo, familia, novidade: dict, agora) -> bool` (só `aberta`).
    - `marcar_usada(conn, canal, indicacao_id, run_id, agora) -> bool` (`WHERE estado='aberta'`).
    - `fechar(canal, indicacao_id, estado: Literal["reprovada", "vencida"], *, codigo, motivo, agora, conn=None) -> bool` (só de `aberta`).
    - `descartar(canal, indicacao_id, conta, motivo: str | None, agora) -> dict` (uma transação `immediate`: `KeyError` se não existe no canal, `IndicacaoNaoAberta` se não está `aberta`; grava `descartada`, `decidida_por`, `motivo`, `fechada_em` e o evento `indicacao_descartada` com `detalhe = id`).
    - `vencer(canal, *, agora, dias) -> int` (abertas sem pedido com `criada_em <= agora - dias`, `motivo_codigo='vencida'`); `fechar_pedidos_orfaos(canal, *, agora) -> int` (Decisões).

- [ ] **Step 1: Write the failing tests**
  - `test_migracao_v24_cria_indicacoes`: `LATEST_SCHEMA_VERSION == 24`; a tabela e os índices `idx_mente_canal_indicacoes_*` existem. Em `test_migrations.py`, criar `_desfazer_v24(conn)` (drop da tabela) e chamá-lo no começo de `_desfazer_v23`; `test_migracao_v23_cria_fila_e_semeia_marcas` passa a afirmar `migrate(db) == LATEST_SCHEMA_VERSION`.
  - `test_criar_e_obter_decodifica_json` (`evidencia["licoes"] == [1]`, `verificacao["autores"] == {"Seneca": 2}`, `tema_chave == "tema"`, `verificada_em` igual ao do dict).
  - `test_mesmo_tema_aberto_levanta_duplicada` (`IndicacaoDuplicada.existente` é a primeira; a do pedido com o mesmo tema não colide; depois de fechar a primeira, criar de novo passa).
  - `test_marcar_usada_so_de_aberta` (segunda chamada `False`; `run_id` gravado), `test_fechar_so_de_aberta`.
  - `test_descartar_grava_evento_e_recusa_o_resto` (evento `acao='indicacao_descartada'`, `detalhe == id`, `conta_id == "dono"`; de novo → `IndicacaoNaoAberta`; id de outro canal → `KeyError`).
  - `test_vencer_trinta_dias_sem_tocar_pedido_nem_fechadas` (29 dias fica, 30 vence, pedido de 40 dias fica).
  - `test_fechar_pedidos_orfaos` (sessão `concluida` → `reprovada`/`pedido_encerrado`; sessão `em_andamento` → fica).
  - `test_listar_filtra_estados_e_ordena`, `test_contar_abertas_por_origem` (pedido e outras origens fora).
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/repositories/test_mente_canal_indicacoes.py tests/repositories/test_migrations.py -v` → os novos FAIL.
- [ ] **Step 3: Implement** a v24 e o repositório, no estilo de `repositories/mente_canal_variedade.py` (`_instante` nas datas, para a ordem do texto ser a do tempo).
- [ ] **Step 4: Run to verify they pass** — mesmo comando → PASS; `uv run pytest tests/repositories -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): tabela e repositorio das indicacoes de pauta (v24)"`.

---

### Task 3: `verificar_tema` por finalidade e reverificação de indicação

**Files:**
- Modify: `src/forge/domain/mente_canal_plano.py` (`VerificarTema`), `src/forge/services/mente_canal_plano.py` (`PlanoMente.__init__`, `Verificacao`, `_julgar_novidade`, `verificar_tema`)
- Test: `tests/services/test_mente_canal_plano.py` (seção nova `# --- quadro de indicações`, reusando `Falsos`, `_plano`, `_verificar`, `_hist`, `_veredito`, `_autor`)

**Interfaces:**
- Consumes: Tasks 1–2.
- Produces:
  - `VerificarTema` ganha `finalidade: FinalidadeVerificacao = "gerar"` e `indicacao_id: IdIndicacao | None = None`.
  - `PlanoMente.__init__(..., tipo_sessao: str | None = None)`; atributos novos `self.indicacoes = IndicacoesRepository(db)`, `self._indicacoes_julgadas: set[str]`, `self._indicacoes_criadas = 0`, `self.indicacao_pedido: str | None = None` (preenchido na Task 7).
  - `Verificacao` ganha, com padrão: `tema: str = ""`, `titulo: str = ""`, `promessa: str = ""`, `consultas: list[str]`, `aprovadas: list[Passagem]` (antes do filtro de autor), `demanda: dict | None = None`, `modo: FinalidadeVerificacao = "gerar"`, `julgada_em: datetime | None = None`.
  - `_julgar_novidade(candidata: PautaCandidata, historico) -> VereditoNovidade | None` (recebe a candidata, não mais `VerificarTema`).
  - `_verificacao_gravavel(v: Verificacao) -> dict` e `_novidade_gravavel(v: Verificacao, mesmo_assunto_de: str | None = None) -> dict` (formas das Decisões).
  - O filtro de autor de `verificar_tema` passa a usar `sem_autores_travados` (mesmo comportamento no modo `gerar`).
  - Ordem nova em `verificar_tema`: limites (como hoje); `indicacao_id` (ou, na Task 7, a do pedido) resolvida e conferida; `por_tema(..., estados=("reprovada",))` com `motivo_codigo='tema_parecido'` → `tema_parecido` sem juiz; rotulador; juiz; o resto como nas Decisões. Saída `variedade` ganha `modo` e, com alvo, `indicacao_id`.

- [ ] **Step 1: Write the failing tests**
  - `test_modo_indicar_nao_recusa_familia_nem_eixo_nem_tira_autor` (`_hist` com eixo `estoicismo` duas vezes, família `trabalho` e autor `Epictetus` travado; `falsos.padrao` com passagens de `Epictetus`; `_plano(..., tipo_sessao="estudos")`; o juiz diz família `trabalho`, eixo `estoicismo`: saída `sustentado is True`, `descartadas_por_autor == 0`, `variedade["modo"] == "indicar"`, `variedade["liberada"] is False`, `variedade["trava"] == "eixo_repetido"`; registro em `plano._verificados["tema"]` com `aprovadas` igual a `falsos.padrao`).
  - `test_finalidade_indicar_vale_fora_do_estudos` (`tipo_sessao=None`, `finalidade="indicar"` → sem recusa de família).
  - `test_produtor_em_modo_gerar_segue_recusando_familia` (`tipo_sessao="produtor"` com a `finalidade` padrão `"gerar"` → `familia_repetida` antes do acervo, como na Fase 1; com `finalidade="indicar"` a mesma pauta passa, porque só o Estudos e o Analista têm o modo forçado).
  - `test_tema_parecido_no_estudos_grava_reprovada` (uma linha `reprovada`, `origem == "estudo"`, `motivo_codigo == "tema_parecido"`, `novidade["mesmo_assunto_de"]` é a chave do vídeo; no Produtor nada é gravado).
  - `test_tema_ja_reprovado_recusa_sem_chamar_o_juiz` (`len(falsos.julgamentos_novidade)` não muda; `falsos.consultas == []`).
  - `test_reverificar_indicacao_atualiza_verificacao` (indicação criada pelo repositório com `verificada_em` de 8 dias; depois da chamada com `indicacao_id`: `verificada_em == AGORA`, passagens novas, `id in plano._indicacoes_julgadas`).
  - `test_reverificar_indicacao_nao_sustentada_reprova` (`motivo_codigo == "nao_sustentado"`).
  - `test_reverificar_indicacao_travada_fica_aberta` (modo `gerar`, família recente → `RecusaRegra("familia_repetida")` e a indicação segue `aberta`).
  - `test_reverificar_autor_travado_no_modo_gerar_fica_aberta_com_todas_as_passagens` (sustentada antes do filtro, não depois → `aberta`; `verificacao["passagens"]` traz também as do autor travado).
  - `test_reverificar_com_tema_diferente_recusa`, `test_reverificar_indicacao_fechada_recusa_indisponivel`, `test_reverificar_indicacao_de_outro_pedido_recusa` (`indicacao_do_pedido`).
  - Os testes da Fase 1 (`test_tema_parecido_recusa_antes_do_acervo`, `test_autor_travado_sai_na_verificacao_e_gerar_recusa`, …) continuam passando sem mudança.
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/services/test_mente_canal_plano.py -k "indicar or reverificar or reprovad" -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run to verify they pass** — `uv run pytest tests/services/test_mente_canal_plano.py -q` → PASS; `uv run pytest tests -k mente_canal -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): verificar_tema no modo indicar e reverificacao de indicacao"`.

---

### Task 4: `indicar_pauta` (evidência, origem, tetos, duplicata)

**Files:**
- Modify: `src/forge/services/mente_canal_plano.py` (`PlanoMente.indicar_pauta`, `_criar_indicacao`)
- Test: `tests/services/test_mente_canal_plano.py`

**Interfaces:**
- Consumes: Tasks 1–3; `BoardRepository(db, dono, canal).ler()` (`rascunho.guardadas`), `EstudosRepository.video`, `mente_canal_licoes`, `catalogo_canal`.
- Produces:
  - `PlanoMente.indicar_pauta(e: IndicarPauta) -> dict` — ordem das recusas: `origem_nao_permitida`, `tema_nao_verificado` (sem registro desta execução), `indicacao_descartada`, `tema_parecido` (reprovada pelo assunto), `evidencia_obrigatoria`, `licao_desconhecida`, `video_nao_estudado`, `video_desconhecido` (`dado_canal.video_id` fora de `catalogo_canal`), `ideia_desconhecida`, `limite_indicacoes_rodada`, e na transação `limite_indicacoes_abertas` e `indicacao_duplicada` (a mensagem cita o id da aberta). Devolve `{"indicacao_id", "estado": "aberta", "origem", "eixo", "familia", "autores_principais", "novidade": "julgada"|"nao_julgada", "trava_agora": codigo | None}`; log `mente_canal_indicacao_criada`.
  - `_criar_indicacao(*, origem, tema, titulo, promessa, angulo, evidencia: dict, verificacao: Verificacao, com_teto: bool) -> str` — usada também pela indicação implícita (Task 6), que passa `com_teto=False`.
  - Estado gravado: título e promessa da entrada (ou, vazios, os da verificação), eixo e família da verificação, `agente = tipo_sessao`, `sessao_id`, demanda resumida da verificação em `evidencia["demanda"]`.

- [ ] **Step 1: Write the failing tests**
  - `test_indicar_exige_tema_verificado_nesta_execucao` (outra instância de `PlanoMente` → `tema_nao_verificado`).
  - `test_indicar_estudo_exige_licao_ou_video_estudado` (vazio → `evidencia_obrigatoria`; vídeo não estudado → `video_nao_estudado`; lição de outro canal → `licao_desconhecida`; com um vídeo estudado → linha `aberta`, `evidencia["videos"] == [vid]`, `agente == "estudos"`).
  - `test_indicar_analise_exige_dado_do_canal` (vídeo fora do catálogo → `video_desconhecido`; no catálogo → `aberta`).
  - `test_origem_presa_ao_agente` (estudos com `analise` e produtor com `estudo` → `origem_nao_permitida`).
  - `test_ideia_do_board_tem_de_estar_guardada` (id inexistente → `ideia_desconhecida`; ideia guardada → `evidencia["ideia_board"] == {"id": ..., "titulo": ...}`).
  - `test_tetos_por_rodada_e_de_abertas` (`mente_canal_max_indicacoes_rodada=3`: a quarta → `limite_indicacoes_rodada`; com 20 abertas `estudo` gravadas pelo repositório, nova instância → `limite_indicacoes_abertas`).
  - `test_reserva_passa_com_quadro_cheio` (Review Focus 1: 20 abertas `estudo`; `tipo_sessao="produtor"`, origem `reserva_acervo` → criada).
  - `test_mesmo_tema_aberto_vira_indicacao_duplicada`, `test_tema_descartado_nao_volta` (`indicacao_descartada`).
  - `test_indicacao_leva_verificacao_e_veredito` (`verificacao["autores"]`, `verificacao["passagens"]`, `verificada_em == AGORA.isoformat()`, `novidade["julgada"] is True`, eixo e família do juiz; nenhuma chamada nova ao juiz).
  - `test_indicacao_travada_pela_familia_fica_aberta` (estudos: `trava_agora == "familia_repetida"` e `estado == "aberta"`).
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/services/test_mente_canal_plano.py -k "indicar or indicacao" -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run to verify they pass** — `uv run pytest tests/services/test_mente_canal_plano.py -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): indicar_pauta com evidencia, origem por agente e tetos"`.

---

### Task 5: Quadro filtrado pelas travas e varredura

**Files:**
- Modify: `src/forge/services/mente_canal_plano.py`
- Test: `tests/services/test_mente_canal_plano.py`

**Interfaces:**
- Consumes: Tasks 1–4.
- Produces:
  - `PlanoMente.travas_agora() -> Travas` (histórico **sem** rotular; nada de modelo).
  - `PlanoMente.trava_da_indicacao(ind: dict, travas: Travas) -> tuple[str, str] | None` (Decisões; passagens gravadas relidas por `Passagem.model_validate`; eixo nulo conta como `sem_eixo`).
  - `PlanoMente.quadro_de_indicacoes(*, liberadas: bool = True, limite: int = 10) -> dict` → `{"indicacoes": [...], "abertas", "travadas", "listadas", "cortadas"}`; cada item `{"id", "tema", "titulo", "promessa", "angulo", "origem", "eixo", "familia", "autores_principais", "livros"` (títulos, até 5)`, "evidencia"` (`licoes`, `videos`, `dado_canal`, `ideia_board` só o título, `demanda` só `total_sugestoes`)`, "verificacao_valida", "verificada_em", "criada_em"}`, mais `"trava"` (`{codigo, mensagem}` ou `None`) quando `liberadas=False`. Fora: pedido, sem verificação, criada há 30 dias ou mais.
  - `PlanoMente.manter_quadro() -> dict` → `{"vencidas": int, "pedidos_fechados": int}`.

- [ ] **Step 1: Write the failing tests**
  - `test_quadro_filtra_as_travadas_e_conta` (três abertas: eixo travado, família recente, livre → `liberadas=True` lista só a livre, `travadas == 2`, `abertas == 3`; `liberadas=False` lista as três com `trava["codigo"]` em `eixo_repetido`, `familia_repetida`, `None`).
  - `test_quadro_aplica_o_filtro_de_autor_no_consumo` (Review Focus 4: passagens gravadas `A`, `A`, `B`, `A` travado, `research_min_sources=2` → `autor_repetido`; com `research_min_sources=1` → livre e `autores_principais == ["B"]`; depois de sair `A` da janela (`_hist` mais novos), a mesma indicação volta à lista).
  - `test_quadro_nao_lista_pedido_nem_sem_verificacao_nem_velha`.
  - `test_quadro_marca_verificacao_vencida` (`verificada_em` de 8 dias → `verificacao_valida is False`, mas listada).
  - `test_quadro_nao_chama_o_rotulador` (`falsos.rotulos` definido; `falsos.rotulagens == []` depois da chamada).
  - `test_quadro_fica_abaixo_do_limite` (25 abertas de textos longos, `limite=20` → `len(json.dumps(saida, ensure_ascii=False)) <= 7000` e `cortadas > 0`).
  - `test_manter_quadro_vence_e_fecha_pedidos_orfaos`.
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/services/test_mente_canal_plano.py -k "quadro" -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run to verify they pass** — `uv run pytest tests/services/test_mente_canal_plano.py -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): quadro de indicacoes filtrado pelas travas e varredura"`.

---

### Task 6: `gerar_video` consome uma indicação

**Files:**
- Modify: `src/forge/domain/mente_canal_plano.py` (`NovaPautaMente`), `src/forge/services/mente_canal_plano.py` (`gerar_video`, `_indicacao_para_gerar`)
- Test: `tests/services/test_mente_canal_plano.py`, `tests/domain/test_mente_canal_plano.py`

**Interfaces:**
- Consumes: Tasks 1–5.
- Produces:
  - `NovaPautaMente`: `indicacao_id: IdIndicacao | None = None`, `origem: OrigemPauta | None = None`, `model_validator` que exige um dos dois; `pauta()` exclui também `indicacao_id`.
  - `PlanoMente._indicacao_para_gerar(e: NovaPautaMente) -> tuple[dict, Verificacao | None, bool]` (a indicação, a verificação fresca desta execução se houver, e se a novidade foi julgada nesta execução): resolve explícita, do pedido (Task 7 liga) ou implícita (`_criar_indicacao(..., com_teto=False)`; `IndicacaoDuplicada` → usa a existente) e faz toda a conferência de fora da transação das Decisões, inclusive gravar a verificação fresca e o rejulgamento.
  - `gerar_video` devolve também `"indicacao_id"` e `"origem"`. Recusas novas: `indicacao_obrigatoria`, `indicacao_indisponivel`, `verificacao_vencida`, `tema_diferente_da_indicacao`, `tema_parecido` (rejulgamento), `limite_julgamentos`. As descrições da ferramenta e os prompts que dizem "`gerar_video` não julga de novo" só mudam na Task 8; até lá os testes deles seguem valendo porque só leem texto.

- [ ] **Step 1: Write the failing tests**
  - `test_gerar_com_indicacao_de_outra_execucao` (plano A `tipo_sessao="estudos"` verifica e indica; plano B `tipo_sessao="produtor"`, outra sessão, gera com `indicacao_id` sem verificar: run criada, indicação `usada` com `run_id`, snapshot `variedade["indicacao_id"] == id` e `variedade["origem"] == "estudo"`, o juiz chamado uma vez em B, `plano_b._verificacoes == 0`).
  - `test_gerar_rejulga_e_reprova_o_mesmo_assunto` (em B o juiz aponta um vídeo → `tema_parecido`, indicação `reprovada`, nenhuma run).
  - `test_rejulgamento_que_falha_segue_sem_julgar` (`falsos.novidade_erro` em B → run criada com `novidade == "nao_julgada"` e a família gravada na indicação usada na trava).
  - `test_rejulgamento_atualiza_a_familia_e_a_trava_usa_a_nova` (veredicto novo com família recente → `familia_repetida`, indicação continua `aberta` com a família nova).
  - `test_rejulgamento_rotula_o_longo_novo_do_criador` (depois de indicar, entra um longo do criador sem família; em B o rotulador é chamado antes do juiz (`falsos.rotulagens` com esse item) e a família rotulada entra na janela → `familia_repetida`).
  - `test_verificado_nesta_execucao_nao_rejulga` (B verifica o tema com o juiz falhando e gera com `indicacao_id`: `len(falsos.julgamentos_novidade) == 2`, só os da verificação; run `nao_julgada`). Os testes da Fase 1 de juiz que falha (`test_juiz_falha_duas_vezes_usa_eixo_declarado_e_nao_trava_familia`, `test_sem_juiz_nao_tenta_de_novo_e_usa_o_eixo_declarado`) passam sem mudança.
  - `test_reserva_implicita_travada_na_transacao_fica_aberta` (eixo travado entre a verificação e a geração, como `test_trava_conferida_na_transacao` → `eixo_repetido` e a indicação implícita segue `aberta`).
  - `test_sem_verificacao_vem_antes_da_origem` (produtor, `origem="criador"`, sem verificar → `tema_nao_verificado`, como `test_ciclo_sem_video_do_dia_diz_a_causa_da_recusa` de `tests/services/test_mente_canal.py` espera).
  - `test_verificacao_vencida_recusa_e_reverificar_libera` (8 dias → `verificacao_vencida` e `aberta`; `verificar_tema(indicacao_id=...)` em B e depois `gerar_video` → run).
  - `test_estudo_sem_indicacao_e_obrigatoria` (`_pauta(origem="estudo")` → `indicacao_obrigatoria`); `test_nova_pauta_exige_indicacao_ou_origem` (em `tests/domain/test_mente_canal_plano.py`: sem os dois → `ValidationError`).
  - `test_reserva_sem_indicacao_cria_a_implicita` (linha `reserva_acervo` `usada`, `agente == "produtor"`).
  - `test_implicita_usa_a_aberta_do_mesmo_tema` (Review Focus 5: aberta `estudo` com o mesmo tema → é ela que fica `usada`; `variedade["origem"] == "estudo"`; uma linha só).
  - `test_conversa_gera_com_origem_criador_implicita` (`tipo_sessao="conversa"`) e `test_produtor_nao_gera_criador_implicito` (`indicacao_obrigatoria`).
  - `test_descarte_entre_a_conferencia_e_a_transacao` (Review Focus 2: envolver `plano._indicacao_para_gerar` para descartar pelo repositório logo depois de conferir → `indicacao_indisponivel`; `aprovacoes_pauta` e `runs` sem linha nova).
  - `test_indicacao_vencida_na_transacao` (criada há 30 dias e não varrida → `indicacao_indisponivel` e a linha vira `vencida`).
  - `test_gerar_semeia_so_as_passagens_liberadas` (passagens gravadas `A`, `B`, `B`, `A` travado depois de indicar, `research_min_sources=2` → `variedade["passagens"]` só as de `B`, `variedade["autores"] == {"B": 2}`).
  - `test_licoes_da_indicacao_ganham_a_aplicacao` (lição da evidência e lição de `e.licoes`, sem repetir, com `indicacao_id` na aplicação).
  - `test_gerar_pela_reserva_com_quadro_cheio` (Review Focus 1: 20 abertas `estudo` travadas, reserva gera).
  - Atualizar `test_snapshot_leva_variedade_e_passagens`: `_pauta()` (reserva) no lugar de `_pauta(origem="estudo")`, `"origem": "reserva_acervo"` e a chave `indicacao_id` no dicionário esperado.
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/services/test_mente_canal_plano.py tests/domain/test_mente_canal_plano.py -v` → os novos FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run to verify they pass** — `uv run pytest tests -k "mente_canal or preparacao or pauta" -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): gerar_video nasce de uma indicacao"`.

---

### Task 7: Pedido de vídeo com tema vira indicação `criador`

**Files:**
- Modify: `src/forge/services/mente_canal_plano.py` (`abrir_indicacao_do_pedido`, `fechar_indicacao_do_pedido`, alvo do pedido em `verificar_tema`/`gerar_video`/`indicar_pauta`, fecho na hora), `src/forge/services/mente_canal.py` (`_executar`), `src/forge/services/mente_canal_agentes.py` (`codigo_da_falta`, bloco `pedido`)
- Test: `tests/services/test_mente_canal_plano.py`, `tests/services/test_mente_canal.py`

**Interfaces:**
- Consumes: Tasks 3–6.
- Produces:
  - `_executar` passa a construir `PlanoMente(..., tipo_sessao=tipo)` (é aqui que o tipo chega ao plano: sem a indicação do pedido na mesma task, o pedido com tema cairia em `indicacao_obrigatoria`) e, depois de `sincronizar_decisoes`, roda `plano.manter_quadro()` guardado (log `mente_canal_quadro_falhou`).
  - `PlanoMente.abrir_indicacao_do_pedido(texto: str) -> str` (idempotente por `do_pedido(sessao_id)`; preenche `self.indicacao_pedido`; pula as checagens de descartada e reprovada).
  - `PlanoMente.fechar_indicacao_do_pedido(codigo: str, motivo: str) -> bool`.
  - Fecho na hora: em `verificar_tema` e `gerar_video` sobre a indicação do pedido, `RecusaRegra` com código em `RECUSAS_QUE_FECHAM_O_PEDIDO` fecha `reprovada` com o código e a mensagem antes de subir; verificação sustentada mas com `trava` (modo `gerar`) também fecha (o código da trava).
  - `codigo_da_falta(repo, canal, sessao_id, ferramentas, codigos) -> str | None` (o código de `_barra_do_passo` do último passo; `_causa_da_falta` passa a usá-la).
  - `_executar`: pedido com tema (`_tema_do_pedido`) chama `abrir_indicacao_do_pedido` antes de `montar_ferramentas`; depois do loop, qualquer desfecho, `fechar_indicacao_do_pedido(codigo_da_falta(...) or "pedido_sem_video", ...)`.
  - `contexto_da_sessao`: `pedido = {"tema", "indicacao_id"}` (`indicacao_id` nulo sem tema).

- [ ] **Step 1: Write the failing tests**
  - `test_pedido_com_tema_gera_pela_indicacao_do_pedido` (adota o tema verificado, `usada` com a run, `origem == "criador"`, `evidencia["pedido"]` é o texto). O teste de hoje `test_pedido_gera_video_fecha_concluida_sem_relatorio_nem_meta_do_dia` (`tests/services/test_mente_canal.py`, `PAUTA` com `"origem": "criador"` e sem `indicacao_id`) continua passando sem mudança na entrada: `verificar_tema` mira a indicação do pedido e `gerar_video` a usa.
  - `test_pedido_recusado_pela_familia_reprova_na_hora` (Review Focus 3: `familia_repetida` → `reprovada` com o código; `gerar_video` com `indicacao_id` de uma indicação do Estudos → `indicacao_do_pedido`; `listar(estados=["aberta"])` sem a do pedido).
  - `test_pedido_nao_sustentado_reprova` (`nao_sustentado`).
  - `test_recusa_de_forma_nao_fecha_o_pedido` (`fluxo_desconhecido` → segue `aberta`; com o fluxo certo gera).
  - `test_gerar_antes_de_verificar_nao_mata_o_pedido` (`gerar_video` primeiro → `tema_nao_verificado`, indicação segue `aberta`; depois `verificar_tema` e `gerar_video` → run).
  - `test_pedido_que_termina_sem_video_fecha_a_indicacao` (em `test_mente_canal.py`: o modelo só responde texto → sessão `concluida`, indicação `reprovada`/`pedido_sem_video`; o contexto trazia `pedido.indicacao_id`).
  - `test_pedido_sem_tema_nao_cria_indicacao_e_usa_o_quadro` (gera com `indicacao_id` de uma do Estudos; run com a marca `pedido`).
  - `test_indicar_criador_no_pedido_com_tema_recusa` (`indicacao_do_pedido`).
  - `test_sessao_vence_as_indicacoes_antigas_no_inicio` (aberta de 31 dias vira `vencida` ao rodar uma sessão do Produtor).
  - `test_ciclo_sem_video_do_dia_diz_a_causa_da_recusa` (parâmetro `gerar_video`, `PAUTA`, `tema_nao_verificado`) continua passando: no Produtor, sem verificação, `tema_nao_verificado` vem antes da origem (Task 6).
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/services/test_mente_canal_plano.py tests/services/test_mente_canal.py -k "pedido or vence" -v` → os novos FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run to verify they pass** — `uv run pytest tests -k mente_canal -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): pedido com tema vira indicacao do criador"`.

---

### Task 8: Ferramentas, agentes, contexto e prompts

**Files:**
- Modify: `src/forge/services/mente_canal_ferramentas.py`, `src/forge/services/mente_canal_agentes.py` (`BLOCOS`, `contexto_da_sessao`, `CAUSAS_DA_FALTA_DE_VIDEO`), `src/forge/domain/mente_canal_agentes.py` (`TETOS_PADRAO`), `src/forge/prompts/mente_canal_agente_produtor.md`, `mente_canal_agente_estudos.md`, `mente_canal_agente_analista.md`, `mente_canal_pedido_video.md`
- Test: `tests/services/test_mente_canal_ferramentas.py`, `tests/services/test_mente_canal_agentes.py`, `tests/services/test_mente_canal.py`, `tests/domain/test_mente_canal_agentes.py`

**Interfaces:**
- Consumes: Tasks 3–7.
- Produces:
  - Em `_ferramentas_de_plano`: `listar_indicacoes` (sempre; `EntradaIndicacoes(liberadas: bool = True, limite: int = Field(10, ge=1, le=20))`) e `indicar_pauta` (só sem pausa; entrada `IndicarPauta`). Descrições dizem a regra da origem e da evidência, os tetos e todas as recusas da Task 4, e levam `AVISO_DADOS`. `verificar_tema` descreve `finalidade` e `indicacao_id`; `gerar_video` descreve `indicacao_id`, a origem só para a reserva (e `criador` na conversa), o rejulgamento da indicação de outra execução e as recusas da Task 6, **inclusive `tema_parecido`**.
  - `PEDIDO_VIDEO |= {"listar_indicacoes", "indicar_pauta"}`; `FERRAMENTAS_AGENTE["estudos"] |= _INDICAR`; `FERRAMENTAS_AGENTE["analista"] |= _INDICAR | {"pesquisar_demanda", "ler_comentarios"}`, com `_INDICAR = frozenset({"catalogo_acervo", "verificar_tema", "indicar_pauta", "listar_indicacoes"})`.
  - `ESCRITA |= {"indicar_pauta"}`; `ESCRITA_SE: dict[str, Callable[[BaseModel], bool]] = {"verificar_tema": lambda e: e.indicacao_id is not None}`, conferido por `_com_trava_de_pausa`.
  - `BLOCOS`: `"indicacoes"` em produtor, estudos e analista; `contexto_da_sessao` monta `plano.quadro_de_indicacoes(liberadas=agente == "produtor", limite=10 if agente == "produtor" else 20)` por `_bloco_guardado`.
  - `CAUSAS_DA_FALTA_DE_VIDEO` com os cinco códigos das Decisões.
  - `TETOS_PADRAO["estudos"] = TetosAgente(30, 180_000, 0.75)`, `TETOS_PADRAO["analista"] = TetosAgente(25, 160_000, 0.80)`.
  - Prompts: **Produtor** — a pauta sai do quadro: ler `indicacoes` do contexto (ou `listar_indicacoes`), escolher a de melhor evidência e demanda, gerar com `indicacao_id` (com `verificacao_valida: false`, antes `verificar_tema` com `indicacao_id`); ideia guardada do Board vira indicação (`verificar_tema` com `finalidade: "indicar"`, `indicar_pauta` com `origem: "criador"` e `ideia_board`); sem indicação que passe, a reserva (`estado_variedade`, `verificar_tema`, `gerar_video` com `origem: "reserva_acervo"`); `tema_parecido` em `gerar_video` (rejulgamento) é a indicação reprovada: escolher outra. **Estudos** — seção "Indicar pautas": depois das análises e lições, opcional, até 3 temas que funcionaram nos vídeos estudados e que o acervo sustenta (`catalogo_acervo`, `verificar_tema`, `indicar_pauta` com `origem: "estudo"` citando lições e vídeos), sem repetir o que `indicacoes` já tem; trava de rodízio ou família não impede indicar. **Analista** — seção "Indicar pautas" antes do relatório: opcional, até 2, a partir dos dados do canal, dos comentários e da demanda (`origem: "analise"`, `dado_canal` com vídeo, medida, período e amostra); o relatório é obrigatório mesmo sem indicação e diz o que foi indicado. **Pedido** — com tema, o código já criou a indicação do pedido (`pedido.indicacao_id`); `verificar_tema` e `gerar_video` a usam sozinhos; qualquer recusa da pauta encerra o pedido (dizer a regra e o que está livre, sem gerar outro tema); sem tema, escolher do quadro (`indicacoes`), depois ideia do Board, depois a reserva.

- [ ] **Step 1: Write the failing tests** (e atualizar os que esta task inverte)
  - Atualizar em `test_mente_canal_ferramentas.py`: `PlanoEspiao` ganha `indicar_pauta(e)` e `quadro_de_indicacoes(liberadas=True, limite=10)` (sem eles a montagem levanta `AttributeError`); `PLANO_LEITURA |= {"listar_indicacoes"}`, `PLANO_ESCRITA |= {"indicar_pauta"}`; `PEDIDO_VIDEO_FERRAMENTAS |= {"listar_indicacoes", "indicar_pauta"}` e o conjunto pausado perde também `indicar_pauta`; `CONVERSA_FERRAMENTAS |= {"listar_indicacoes", "indicar_pauta"}`; em `test_descricoes_falam_do_rodizio_e_do_juiz_de_novidade`, a linha `assert "tema_parecido" not in gerar` vira `assert "tema_parecido" in gerar and "indicacao_id" in gerar`.
  - Atualizar em `test_mente_canal.py`: `test_prompts_do_produtor_nao_dizem_que_gerar_video_recusa_tema_parecido` vira `test_prompts_do_produtor_dizem_que_gerar_video_rejulga_a_indicacao` (o prompt do Produtor cita `tema_parecido` junto de `gerar_video` e de "indicação").
  - `test_estudos_e_analista_indicam` (`{"verificar_tema", "indicar_pauta", "listar_indicacoes", "catalogo_acervo"} <= set(montar(... tipo=...))` nos dois; analista também com `pesquisar_demanda` e `ler_comentarios` com a coleta aberta; shorts e experimentos sem `indicar_pauta`; pedido e produtor com `listar_indicacoes` e `indicar_pauta`). `test_cada_agente_ve_so_o_conjunto_dele` continua exigindo igualdade com `FERRAMENTAS_AGENTE`.
  - `test_indicar_pauta_some_com_a_mente_pausada` e `test_reverificar_indicacao_recusa_com_a_mente_pausada` (pausar depois de montar: `verificar_tema` com `indicacao_id` → `mente_pausada`; sem `indicacao_id` roda).
  - `test_contexto_do_produtor_traz_indicacoes_liberadas` e `test_contexto_do_estudos_traz_as_abertas_com_trava` (em `test_mente_canal_agentes.py`); `test_shorts_nao_recebe_indicacoes`.
  - `test_sessao_do_estudos_indica_em_modo_indicar` (em `test_mente_canal.py`: `preparar_agente(..., "estudos")`, `ModeloRoteirizado` chama `verificar_tema` e `indicar_pauta` com um vídeo estudado, histórico com a família travada → indicação `aberta`, `origem == "estudo"`, `agente == "estudos"`).
  - `test_produtor_sem_video_cita_verificacao_vencida` (último `gerar_video` recusado `verificacao_vencida` → o erro da sessão cita o código).
  - `test_tetos_padrao_cabem_no_teto_diario` passa a esperar `pytest.approx(3.10)`.
  - `test_prompts_falam_do_quadro` (produtor cita `indicacao_id` e `indicacoes`; estudos e analista citam `indicar_pauta`; analista mantém `emitir_relatorio`; pedido cita `pedido.indicacao_id`). Os testes de prompt da Fase 2 (Produtor cita `estado_variedade` e `origem`; pedido cita `verificar_tema`, `gerar_video` e "uma vez") continuam valendo.
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/services/test_mente_canal_ferramentas.py tests/services/test_mente_canal_agentes.py tests/services/test_mente_canal.py tests/domain/test_mente_canal_agentes.py -v` → os novos FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run to verify they pass** — `uv run pytest tests -k "mente_canal" -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): estudos e analista indicam, produtor le o quadro"`.

---

### Task 9: API do quadro

**Files:**
- Create: `src/forge/services/mente_canal_indicacoes.py`
- Modify: `src/forge/api/routes/mente_canal_plano.py`
- Test: `tests/api/test_mente_canal_plano.py`

**Interfaces:**
- Consumes: Tasks 2 e 5 (`trava_da_indicacao`, `travas_agora`, `manter_quadro`); `titulos_das_execucoes` ([services/mente_canal_porque.py](../../../src/forge/services/mente_canal_porque.py)).
- Produces:
  - `indicacoes_para_tela(db, runs_dir: Path, canal: str, linhas: list[dict], *, trava: Callable[[dict], tuple[str, str] | None] | None) -> list[dict]` — resolve em lote: lições (`{"id", "texto"}`), vídeos estudados (`{"video_id", "titulo"}`), vídeo do `dado_canal` (`video_titulo` do catálogo), run usada (`{"id", "titulo"}`) e o vídeo de `mesmo_assunto_de` (título do histórico, quando run ou `yt:`). Item: `id, estado, origem, agente, tema, titulo, promessa, angulo, eixo, familia, autores_principais, livros, verificada_em, novidade {julgada, motivo, julgada_em, mesmo_assunto_de_titulo}, evidencia {licoes, videos, dado_canal, ideia_board, demanda, pedido}, trava {codigo, mensagem} | null` (só `aberta`)`, run, motivo_codigo, motivo, decidida_por, criada_em, fechada_em`.
  - `GET /api/canais/{canal}/mente/indicacoes?estado=&limite=` (`estado: EstadoIndicacao | None`, `limite` 1 a 200, padrão 50): roda `manter_quadro` (erro de banco vira o log `mente_canal_quadro_falhou`, a lista sai mesmo assim) e devolve `{"indicacoes": [...], "abertas": int}`.
  - `POST /api/canais/{canal}/mente/indicacoes/{indicacao_id}/descartar` (corpo opcional `{motivo}` até 500): 200 com o item; 404 `indicacao_desconhecida`; 409 `indicacao_nao_aberta`; a conta é a da sessão.

- [ ] **Step 1: Write the failing tests**
  - `test_lista_indicacoes_com_evidencia_resolvida` (texto da lição, título do vídeo estudado, título do vídeo do catálogo).
  - `test_lista_mostra_a_trava_da_aberta` (`trava["codigo"] == "familia_repetida"`; fechada com `trava is None`).
  - `test_lista_filtra_por_estado_e_vence_as_antigas` (aberta de 31 dias sai como `vencida`).
  - `test_descartar_grava_evento_com_a_conta` (`GET .../mente/eventos` traz `indicacao_descartada` com o id).
  - `test_descartar_nao_aberta_409_e_desconhecida_404` (id de outro canal também 404).
  - `test_lista_usada_traz_a_run`.
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/api/test_mente_canal_plano.py -v` → os novos FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run to verify they pass** — `uv run pytest tests/api -k mente_canal -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(mente): rotas do quadro de indicacoes e descarte"`.

---

### Task 10: "Por que este vídeo" mostra a indicação inteira

**Files:**
- Modify: `src/forge/services/mente_canal_porque.py`, `web/lib/mente-porque.ts`, `web/components/mente-porque.tsx`
- Test: `tests/services/test_mente_canal_porque.py`, `tests/api/test_mente_canal_porque.py`, `web/components/mente-porque.test.tsx`, `web/lib/mente-porque.test.ts`

**Interfaces:**
- Consumes: `indicacoes_para_tela` (Task 9); `ROTULO_AGENTE` (web, `lib/mente-agentes.ts`).
- Produces:
  - `porque_da_execucao` ganha `"indicacao"`: o item de `indicacoes_para_tela` (sem trava) da `variedade.indicacao_id`, ou `None`. `acervo` cai para a verificação da indicação quando não há passo `verificar_tema` antes do `gerar_video` (consultas, livros, passagens até `_MAX_PASSAGENS`, `sustentado: true`); `licoes` junta as da evidência às da entrada de `gerar_video`. `ROTULO_SINAL["listar_indicacoes"] = "Quadro de indicações"`; `indicar_pauta` em `_NAO_SINAL`.
  - Web: `PorqueIndicacao` (tipo do item) e `PorqueVideo.indicacao: PorqueIndicacao | null`; `MentePorque` ganha o passo "Indicação": "Indicada por {agente} ({origem}) em {data}", a evidência com links (lição pelo texto; vídeo estudado para `https://www.youtube.com/watch?v=`; dado do canal para `/canais/{canal}/videos/{id}` com "medida · período · n=amostra"; ideia do Board pelo título; pedido pelo texto; demanda pela frase de hoje), a verificação (livros, autores principais, data) e o juiz (veredicto, família, data, ou "não julgada"). "Por que passou" continua no bloco de variedade (travas do momento).

- [ ] **Step 1: Write the failing tests**
  - `test_porque_mostra_a_indicacao_feita_em_outra_sessao` (indicação do Estudos dias antes; a sessão do Produtor tem só o `gerar_video`: `p["indicacao"]["origem"] == "estudo"`, `p["indicacao"]["evidencia"]["licoes"][0]["texto"]` é a regra, `p["acervo"]["livros"]` vem da indicação, `p["licoes"]` traz a lição).
  - `test_porque_de_run_sem_indicacao_fica_como_antes` (`p["indicacao"] is None`; o resto igual aos testes de hoje).
  - API: `test_porque_traz_a_indicacao` (a chave existe na resposta).
  - Web: `"mostra quem indicou e a evidência com link"`, `"run sem indicação não mostra o passo"`, `"indicação não julgada diz que o juiz falhou"`.
- [ ] **Step 2: Run to verify they fail** — `uv run pytest tests/services/test_mente_canal_porque.py tests/api/test_mente_canal_porque.py -v`; em `web/`: `npx vitest run components/mente-porque.test.tsx lib/mente-porque.test.ts` → FAIL.
- [ ] **Step 3: Implement**, com as classes que o painel já usa (`Passo`, `mente-porque-variedade`).
- [ ] **Step 4: Run to verify they pass** — mesmos comandos → PASS; `npx tsc --noEmit` sem erro.
- [ ] **Step 5: Commit** — `git commit -m "feat(painel): por que este video mostra a indicacao"`.

---

### Task 11: Painel — "Pautas indicadas" na aba Estudos

**Files:**
- Create: `web/lib/mente-indicacoes.ts`, `web/lib/mente-indicacoes.test.ts`, `web/components/mente-indicacoes.tsx`, `web/components/mente-indicacoes.test.tsx`
- Modify: `web/components/mente-estudos.tsx` (`Vista`, `VISTAS`), `web/lib/mente.ts` (`AcaoMente`), `web/components/mente-log.tsx` (`ACOES`)
- Test: os dois novos, `web/components/mente-estudos.test.tsx`, `web/components/mente-log.test.tsx`

**Interfaces:**
- Consumes: rotas da Task 9; `ROTULO_ORIGEM_TEMA` (`lib/mente-porque.ts`), `urlRunPlano` (`lib/mente-plano.ts`), `mensagemDeErro`, `formatarDataHora` (`lib/mente.ts`).
- Produces:
  - `web/lib/mente-indicacoes.ts`: `EstadoIndicacao`, `Indicacao` (o item da Task 9), `ROTULO_ESTADO_INDICACAO` (Aberta, Usada, Reprovada, Descartada, Vencida), `rotuloTrava(codigo: string): string` (`eixo_repetido` "Eixo travado agora", `autor_repetido` "Autor travado agora", `familia_repetida` "Família usada nos últimos longos", outro = o código), `rotuloMotivo(codigo)` (`tema_parecido` "Mesmo assunto de um vídeo do canal", `nao_sustentado` "O acervo não sustentou", `pedido_sem_video`, `pedido_encerrado`, `vencida`; outro = o código), `urlVideoDoCanal(canal, id)`, `fontesIndicacoes = {listar(canal, estado?: EstadoIndicacao), descartar(canal, id, motivo?)}`.
  - `MenteIndicacoes({canal, fontes = fontesIndicacoes})`: filtro "Estado" (Abertas, padrão; Todas; e os outros quatro); cada item com tema e título, origem e estado (`badge`), eixo, família, autores principais, livros, juiz ("Assunto novo" com o motivo, ou "Novidade não julgada"), evidência com links, trava atual na aberta, motivo na fechada, link "Abrir execução" na usada; na aberta, "Descartar" em duas etapas (motivo opcional, "Confirmar descarte", "Cancelar"), relendo a lista depois; erro por `mensagemDeErro`.
  - `MenteEstudos`: `Vista` ganha `"pautas"` ("Pautas indicadas"), renderizada antes do teste de `vazio`, como `"demanda"`.
  - `AcaoMente` ganha `"indicacao_descartada"`; `ACOES.indicacao_descartada = "descartou a pauta indicada"`.

- [ ] **Step 1: Write the failing tests**
  - `mente-indicacoes.test.ts`: `"rotuloTrava cobre as três travas"`, `"rotuloMotivo cobre os motivos de fechamento"`, `"url do vídeo do canal"`.
  - `mente-indicacoes.test.tsx`: `"lista as abertas com evidência e link"`, `"descartar pede confirmação, manda o motivo e relê"`, `"filtro de estado chama a fonte com o estado"`, `"fechada mostra o motivo e não oferece descartar"`, `"usada liga à execução"`, `"falha ao listar mostra a mensagem"`.
  - `mente-estudos.test.tsx`: `"vista Pautas indicadas aparece mesmo sem nada estudado"`.
  - `mente-log.test.tsx`: `"suas ações mostram o descarte de pauta"`.
- [ ] **Step 2: Run to verify they fail** — em `web/`: `npx vitest run lib/mente-indicacoes.test.ts components/mente-indicacoes.test.tsx components/mente-estudos.test.tsx components/mente-log.test.tsx` → FAIL.
- [ ] **Step 3: Implement**, seguindo as classes da aba Estudos (`panel`, `badge`, `btn btn-sm`, `empty-state`).
- [ ] **Step 4: Run to verify they pass** — mesmo comando → PASS; `npx vitest run` e `npx tsc --noEmit` em `web/` → sem falha.
- [ ] **Step 5: Commit** — `git commit -m "feat(painel): pautas indicadas na aba Estudos"`.

---

### Task 12: Documentação e verificação final

**Files:**
- Modify: `CLAUDE.md`, `.env.example`
- Test: suíte inteira

- [ ] **Step 1:** Em `CLAUDE.md`, nova subseção "Mente do canal: quadro de indicações" depois de "Mente do canal: variedade dos longos" (ou depois de "agentes e fila", se a doc da Fase 2 já tiver entrado; em `ba2cd4c` ela ainda não está): tabela e índices da v24, formas gravadas, estados e quem os muda (tabela origem × recusa), modo `indicar` de `verificar_tema` e reverificação por `indicacao_id`, `indicar_pauta` (origem por agente, evidência, tetos só de estudo e análise), `listar_indicacoes` e o bloco `indicacoes`, `trava_da_indicacao` (filtro de autor no consumo), `gerar_video` (indicação explícita, implícita e compatibilidade da conversa; conferência fora e dentro da transação; rejulgamento; snapshot `variedade.indicacao_id`), pedido com tema, varredura e vencimento, tetos novos do Estudos e do Analista, rotas, painel ("Pautas indicadas", "Por que este vídeo"), e o link para a spec e este plano. Na subseção da variedade, corrigir: `gerar_video` não usa mais `origem` como fonte da verdade (vem da indicação); a frase "`tema_parecido` e `limite_julgamentos` só em `verificar_tema` (`gerar_video` não julga de novo)" deixa de valer (o rejulgamento da indicação de outra execução os devolve em `gerar_video`); e "Fora desta fase" deixa de citar o quadro. Em `.env.example`, as quatro variáveis novas com os padrões (7, 30, 3, 20).
- [ ] **Step 2:** `uv run pytest -q` → todos PASS. Em `web/`: `npx vitest run` e `npx tsc --noEmit` → sem falha.
- [ ] **Step 3: Commit** — `git commit -m "docs: quadro de indicacoes da Mente"`.

**Fora desta fase (não fazer):** agenda por código e saída de `agendar_publicacao` (Fase 4), marco da linha do tempo para indicação, variedade nos Shorts, regra de término que obrigue o Estudos ou o Analista a indicar.
