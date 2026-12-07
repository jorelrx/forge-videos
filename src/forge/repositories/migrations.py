from __future__ import annotations

import sqlite3
from collections.abc import Callable

from forge.repositories.connection import Database

from forge.repositories import migracao_insights, migracao_producao_canal

LATEST_SCHEMA_VERSION = 25

SCHEMA_SQL = (
    """
    CREATE TABLE IF NOT EXISTS schema_version (
        id INTEGER PRIMARY KEY CHECK(id = 1),
        version INTEGER NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS videos (
        id TEXT PRIMARY KEY,
        tema TEXT NOT NULL CHECK(length(trim(tema)) > 0),
        tese TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS runs (
        id TEXT PRIMARY KEY,
        video_id TEXT NOT NULL REFERENCES videos(id),
        status TEXT NOT NULL,
        priority INTEGER NOT NULL CHECK(priority BETWEEN 0 AND 100),
        queue_position INTEGER NOT NULL CHECK(queue_position >= 1),
        config_snapshot_json TEXT NOT NULL,
        workflow_version INTEGER NOT NULL CHECK(workflow_version >= 1),
        git_commit TEXT NOT NULL,
        lease_owner TEXT,
        lease_expires_at TEXT,
        pause_requested_at TEXT,
        created_at TEXT NOT NULL,
        started_at TEXT,
        finished_at TEXT,
        failure_code TEXT,
        failure_message TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS stage_runs (
        id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL REFERENCES runs(id),
        stage TEXT NOT NULL,
        attempt INTEGER NOT NULL CHECK(attempt >= 1),
        status TEXT NOT NULL,
        current_items INTEGER NOT NULL DEFAULT 0 CHECK(current_items >= 0),
        total_items INTEGER NOT NULL DEFAULT 0 CHECK(total_items >= 0),
        progress REAL NOT NULL DEFAULT 0 CHECK(progress BETWEEN 0 AND 1),
        gate_status TEXT,
        input_hash TEXT,
        created_at TEXT NOT NULL,
        started_at TEXT,
        finished_at TEXT,
        failure_code TEXT,
        failure_message TEXT,
        UNIQUE(run_id, id),
        UNIQUE(run_id, stage, attempt)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS work_items (
        id TEXT PRIMARY KEY,
        stage_run_id TEXT NOT NULL REFERENCES stage_runs(id),
        item_key TEXT NOT NULL,
        status TEXT NOT NULL,
        input_json TEXT NOT NULL,
        input_hash TEXT NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts >= 0),
        duration_ms INTEGER CHECK(duration_ms >= 0),
        failure_code TEXT,
        failure_message TEXT,
        UNIQUE(stage_run_id, id),
        UNIQUE(stage_run_id, item_key)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS artifacts (
        id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL REFERENCES runs(id),
        stage_run_id TEXT REFERENCES stage_runs(id),
        work_item_id TEXT REFERENCES work_items(id),
        kind TEXT NOT NULL,
        relative_path TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        size_bytes INTEGER NOT NULL CHECK(size_bytes >= 0),
        mime_type TEXT NOT NULL,
        metadata_json TEXT NOT NULL,
        is_current INTEGER NOT NULL DEFAULT 1 CHECK(is_current IN (0, 1)),
        created_at TEXT NOT NULL,
        FOREIGN KEY (run_id, stage_run_id) REFERENCES stage_runs(run_id, id),
        FOREIGN KEY (stage_run_id, work_item_id) REFERENCES work_items(stage_run_id, id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id TEXT REFERENCES runs(id),
        stage_run_id TEXT REFERENCES stage_runs(id),
        work_item_id TEXT REFERENCES work_items(id),
        kind TEXT NOT NULL,
        level TEXT NOT NULL,
        message TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        CHECK(stage_run_id IS NULL OR run_id IS NOT NULL),
        CHECK(work_item_id IS NULL OR (stage_run_id IS NOT NULL AND run_id IS NOT NULL)),
        FOREIGN KEY (run_id, stage_run_id) REFERENCES stage_runs(run_id, id),
        FOREIGN KEY (stage_run_id, work_item_id) REFERENCES work_items(stage_run_id, id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS commands (
        id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL REFERENCES runs(id),
        type TEXT NOT NULL,
        stage TEXT,
        idempotency_key TEXT NOT NULL,
        status TEXT NOT NULL,
        result_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        applied_at TEXT,
        UNIQUE(run_id, idempotency_key)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_runs_queue
    ON runs(status, priority DESC, queue_position ASC, created_at ASC)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_stage_runs_current
    ON stage_runs(run_id, stage, attempt DESC)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_artifacts_current
    ON artifacts(run_id, is_current, kind)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_events_cursor
    ON events(run_id, id)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_commands_pending
    ON commands(status, created_at)
    """,
)


def _validate_schema_version_table(conn) -> None:
    columns = list(conn.execute("PRAGMA table_info(schema_version)"))
    column_by_name = {column[1]: column for column in columns}
    if len(columns) != 2 or set(column_by_name) != {"id", "version"}:
        raise RuntimeError(
            "Schema incompatível: schema_version requer colunas id e version; "
            "migração necessária"
        )

    if column_by_name["id"][5] != 1 or column_by_name["version"][5] != 0:
        raise RuntimeError(
            "Schema incompatível: schema_version requer id como única chave primária; "
            "migração necessária"
        )

    conn.execute("SAVEPOINT validate_schema_version_singleton")
    try:
        try:
            conn.execute(
                "INSERT INTO schema_version (id, version) VALUES (?, ?)",
                (2, LATEST_SCHEMA_VERSION),
            )
        except sqlite3.IntegrityError:
            singleton_constraint_enforced = True
        else:
            singleton_constraint_enforced = False
    finally:
        conn.execute("ROLLBACK TO SAVEPOINT validate_schema_version_singleton")
        conn.execute("RELEASE SAVEPOINT validate_schema_version_singleton")

    if not singleton_constraint_enforced:
        raise RuntimeError(
            "Schema incompatível: schema_version requer CHECK(id = 1) para singleton "
            "físico; migração necessária"
        )


def _validate_schema_version(conn) -> None:
    rows = conn.execute("SELECT id, version FROM schema_version").fetchall()
    if not rows:
        conn.execute(
            "INSERT INTO schema_version (id, version) VALUES (?, ?)",
            (1, LATEST_SCHEMA_VERSION),
        )
        rows = conn.execute("SELECT id, version FROM schema_version").fetchall()

    if len(rows) != 1 or rows[0][0] != 1:
        raise RuntimeError(
            "Schema incompatível: schema_version deve conter exatamente uma versão; "
            "migração necessária"
        )

    version = rows[0][1]
    if version != LATEST_SCHEMA_VERSION:
        raise RuntimeError(
            "Schema incompatível: migração necessária "
            f"(banco={version}, código={LATEST_SCHEMA_VERSION})"
        )


def _create_v1_if_absent(conn: sqlite3.Connection) -> None:
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    if "schema_version" not in tables:
        for statement in SCHEMA_SQL:
            conn.execute(statement)
        _validate_schema_version_table(conn)
        conn.execute(
            "INSERT INTO schema_version (id, version) VALUES (?, ?)",
            (1, 1),
        )
    else:
        _validate_schema_version_table(conn)


def _column_exists(conn: sqlite3.Connection, table: str, column: str) -> bool:
    columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    return column in columns


def _upgrade_v1_to_v2(conn: sqlite3.Connection) -> None:
    if not _column_exists(conn, "runs", "is_read_only"):
        conn.execute(
            "ALTER TABLE runs ADD COLUMN is_read_only "
            "INTEGER NOT NULL DEFAULT 0 CHECK(is_read_only IN (0, 1))"
        )


def _upgrade_v2_to_v3(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS fluxos_geracao (
            id TEXT PRIMARY KEY,
            nome TEXT NOT NULL,
            descricao TEXT NOT NULL,
            instrucoes TEXT NOT NULL
        )
        """
    )


def _upgrade_v3_to_v4(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE contas (
        id TEXT PRIMARY KEY, nome TEXT NOT NULL, avatar TEXT, ultimo_canal_id TEXT)""")
    conn.execute("""CREATE TABLE sessoes (
        digest TEXT PRIMARY KEY, conta_id TEXT NOT NULL REFERENCES contas(id),
        expira REAL NOT NULL, revogada INTEGER NOT NULL DEFAULT 0)""")
    conn.execute("""CREATE TABLE tentativas_oidc (
        state TEXT PRIMARY KEY, navegador TEXT NOT NULL, nonce TEXT NOT NULL,
        retorno TEXT NOT NULL, expira REAL NOT NULL)""")
    conn.execute("""CREATE TABLE acesso_canais (
        conta_id TEXT NOT NULL REFERENCES contas(id), canal_id TEXT NOT NULL,
        titulo TEXT NOT NULL, thumbnail TEXT, credencial TEXT, escopos TEXT NOT NULL DEFAULT '',
        PRIMARY KEY(conta_id,canal_id))""")


def _upgrade_v6_to_v7(conn: sqlite3.Connection) -> None:
    for coluna in ("views_total", "comentarios_total", "curtidas_total"):
        conn.execute(f"ALTER TABLE catalogo_canal ADD COLUMN {coluna} INTEGER")
    conn.execute("UPDATE leituras_canal SET proxima=0 WHERE tipo='catalogo'")


def _upgrade_v7_to_v8(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE boards_criativos (
        conta_id TEXT NOT NULL REFERENCES contas(id), canal_id TEXT NOT NULL,
        dados TEXT NOT NULL, dono TEXT, operacao TEXT, expira REAL,
        PRIMARY KEY(conta_id,canal_id))""")


def _upgrade_v8_to_v9(conn: sqlite3.Connection) -> None:
    # Uma aprovação por revisão do rascunho: a chave única é o que torna a
    # aprovação idempotente quando a resposta se perde ou duas abas aprovam.
    conn.execute("""CREATE TABLE aprovacoes_pauta (
        id TEXT PRIMARY KEY, conta_id TEXT NOT NULL REFERENCES contas(id), canal_id TEXT NOT NULL,
        revisao INTEGER NOT NULL, pauta TEXT NOT NULL, fluxo_id TEXT NOT NULL,
        run_id TEXT NOT NULL REFERENCES runs(id), criada_em TEXT NOT NULL,
        UNIQUE(conta_id, canal_id, revisao))""")
    conn.execute("CREATE INDEX idx_aprovacoes_pauta_run ON aprovacoes_pauta(run_id)")


def _upgrade_v9_to_v10(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE shorts_lotes (
        id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id),
        status TEXT NOT NULL CHECK(status IN ('gerando','pronto','falhou')),
        roteiro_sha256 TEXT NOT NULL, descartes_json TEXT NOT NULL DEFAULT '[]',
        erro TEXT, criado_em TEXT NOT NULL, concluido_em TEXT)""")
    conn.execute("""CREATE TABLE shorts_propostas (
        id TEXT PRIMARY KEY, lote_id TEXT NOT NULL REFERENCES shorts_lotes(id),
        indice INTEGER NOT NULL, proposta_json TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('proposta','aprovada','descartada')),
        short_run_id TEXT REFERENCES runs(id),
        UNIQUE(lote_id, indice))""")
    conn.execute("CREATE INDEX idx_shorts_lotes_run ON shorts_lotes(run_id)")
    # Um lote por vez por run longa: o índice parcial fecha a corrida de dois cliques.
    conn.execute(
        "CREATE UNIQUE INDEX idx_shorts_lotes_gerando ON shorts_lotes(run_id) "
        "WHERE status = 'gerando'"
    )


def _upgrade_v10_to_v11(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE mentes_canal (
        canal_id TEXT PRIMARY KEY, dono TEXT NOT NULL,
        ativa INTEGER NOT NULL DEFAULT 0, pausada INTEGER NOT NULL DEFAULT 0,
        ultimo_ciclo_diario TEXT, criada_em TEXT NOT NULL)""")
    # Sem CHECK em `acao`: as fases seguintes gravam decisões do criador neste
    # mesmo log, e um CHECK obrigaria a reconstruir a tabela. Quem valida é o
    # tipo `AcaoEvento` no repositório.
    conn.execute("""CREATE TABLE mente_canal_eventos (
        id INTEGER PRIMARY KEY AUTOINCREMENT, canal_id TEXT NOT NULL, conta_id TEXT NOT NULL,
        acao TEXT NOT NULL, criado_em TEXT NOT NULL)""")
    conn.execute("CREATE INDEX idx_mente_canal_eventos_canal ON mente_canal_eventos(canal_id, id)")
    conn.execute("""CREATE TABLE mente_canal_sessoes (
        id TEXT PRIMARY KEY, canal_id TEXT NOT NULL, tipo TEXT NOT NULL,
        estado TEXT NOT NULL, conta_id TEXT, modelo TEXT NOT NULL,
        tokens_entrada INTEGER NOT NULL DEFAULT 0, tokens_saida INTEGER NOT NULL DEFAULT 0,
        custo_usd REAL, ferramentas INTEGER NOT NULL DEFAULT 0,
        erro_codigo TEXT, erro TEXT, iniciada_em TEXT NOT NULL, terminada_em TEXT)""")
    conn.execute(
        "CREATE INDEX idx_mente_canal_sessoes_canal ON mente_canal_sessoes(canal_id, iniciada_em)"
    )
    # Uma sessão em andamento por canal: o índice parcial fecha a corrida de dois disparos.
    conn.execute(
        "CREATE UNIQUE INDEX idx_mente_canal_uma_ativa ON mente_canal_sessoes(canal_id) "
        "WHERE estado = 'em_andamento'"
    )
    conn.execute("""CREATE TABLE mente_canal_mensagens (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sessao_id TEXT NOT NULL REFERENCES mente_canal_sessoes(id), ordem INTEGER NOT NULL,
        papel TEXT NOT NULL CHECK(papel IN ('criador','mente')),
        texto TEXT NOT NULL, criada_em TEXT NOT NULL, UNIQUE(sessao_id, ordem))""")
    conn.execute("""CREATE TABLE mente_canal_passos (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sessao_id TEXT NOT NULL REFERENCES mente_canal_sessoes(id), ordem INTEGER NOT NULL,
        ferramenta TEXT NOT NULL, entrada_json TEXT NOT NULL, saida_json TEXT NOT NULL,
        estado TEXT NOT NULL CHECK(estado IN ('ok','erro','recusado')),
        duracao_ms INTEGER NOT NULL, criado_em TEXT NOT NULL, UNIQUE(sessao_id, ordem))""")
    conn.execute("""CREATE TABLE mente_canal_notas (
        id INTEGER PRIMARY KEY AUTOINCREMENT, canal_id TEXT NOT NULL,
        sessao_id TEXT REFERENCES mente_canal_sessoes(id), texto TEXT NOT NULL,
        criada_em TEXT NOT NULL)""")
    conn.execute("CREATE INDEX idx_mente_canal_notas_canal ON mente_canal_notas(canal_id, id)")
    conn.execute("""CREATE TABLE mente_canal_relatorios (
        id INTEGER PRIMARY KEY AUTOINCREMENT, canal_id TEXT NOT NULL,
        sessao_id TEXT REFERENCES mente_canal_sessoes(id), relatorio_json TEXT NOT NULL,
        criado_em TEXT NOT NULL)""")
    conn.execute(
        "CREATE INDEX idx_mente_canal_relatorios_canal ON mente_canal_relatorios(canal_id, id)"
    )
    # Uma linha por chamada de modelo, gravada na hora: o teto diário soma o que
    # foi gasto no dia, mesmo de sessão que caiu antes de fechar ou de conversa
    # reaberta em outro dia (o total da sessão fica só para exibição).
    conn.execute("""CREATE TABLE mente_canal_gastos (
        id INTEGER PRIMARY KEY AUTOINCREMENT, canal_id TEXT NOT NULL,
        sessao_id TEXT NOT NULL REFERENCES mente_canal_sessoes(id),
        tokens_entrada INTEGER NOT NULL, tokens_saida INTEGER NOT NULL,
        custo_usd REAL, criado_em TEXT NOT NULL)""")
    conn.execute(
        "CREATE INDEX idx_mente_canal_gastos_canal ON mente_canal_gastos(canal_id, criado_em)"
    )


def _upgrade_v11_to_v12(conn: sqlite3.Connection) -> None:
    """Estudos da Mente (Fase 2): referências, canais e vídeos estudados, lições e cota."""
    conn.execute("ALTER TABLE mente_canal_eventos ADD COLUMN detalhe TEXT")
    conn.execute("""CREATE TABLE mente_canal_referencias (
        canal_id TEXT NOT NULL, ref_canal_id TEXT NOT NULL, titulo TEXT, handle TEXT,
        estado TEXT NOT NULL CHECK(estado IN ('lista','sugerido','descartado')),
        origem TEXT NOT NULL CHECK(origem IN ('criador','destaque','busca','estudo')),
        origem_detalhe TEXT, conta_id TEXT,
        criada_em TEXT NOT NULL, atualizada_em TEXT NOT NULL,
        PRIMARY KEY (canal_id, ref_canal_id))""")
    conn.execute("""CREATE TABLE mente_canal_canais_estudados (
        canal_id TEXT NOT NULL, ref_canal_id TEXT NOT NULL, titulo TEXT, handle TEXT,
        link TEXT, inscritos INTEGER, total_videos INTEGER,
        frequencia_dias REAL, mediana_views REAL, estudado_em TEXT NOT NULL,
        PRIMARY KEY (canal_id, ref_canal_id))""")
    conn.execute("""CREATE TABLE mente_canal_videos_estudados (
        canal_id TEXT NOT NULL, video_id TEXT NOT NULL, ref_canal_id TEXT NOT NULL,
        titulo TEXT, link TEXT, publicado_em TEXT, duracao_s INTEGER,
        formato TEXT NOT NULL CHECK(formato IN ('longo','short')),
        views INTEGER, likes INTEGER, comentarios INTEGER, tags_json TEXT,
        descricao TEXT, categoria TEXT, thumbnail_url TEXT, thumbnail_arquivo TEXT,
        transcricao_estado TEXT NOT NULL DEFAULT 'pendente'
            CHECK(transcricao_estado IN ('ok','sem_transcricao','pendente')),
        transcricao_motivo TEXT, outlier REAL, estudado_em TEXT NOT NULL,
        PRIMARY KEY (canal_id, video_id))""")
    conn.execute(
        "CREATE INDEX idx_mente_canal_videos_estudados_ref "
        "ON mente_canal_videos_estudados(canal_id, ref_canal_id)"
    )
    conn.execute("""CREATE TABLE mente_canal_retratos (
        id INTEGER PRIMARY KEY AUTOINCREMENT, canal_id TEXT NOT NULL, video_id TEXT NOT NULL,
        views INTEGER, likes INTEGER, comentarios INTEGER, coletado_em TEXT NOT NULL)""")
    conn.execute(
        "CREATE INDEX idx_mente_canal_retratos_video "
        "ON mente_canal_retratos(canal_id, video_id, coletado_em)"
    )
    conn.execute("""CREATE TABLE mente_canal_transcricoes (
        canal_id TEXT NOT NULL, video_id TEXT NOT NULL, idioma TEXT, texto TEXT NOT NULL,
        coletada_em TEXT NOT NULL, PRIMARY KEY (canal_id, video_id))""")
    conn.execute("""CREATE TABLE mente_canal_analises (
        id INTEGER PRIMARY KEY AUTOINCREMENT, canal_id TEXT NOT NULL, video_id TEXT NOT NULL,
        sessao_id TEXT REFERENCES mente_canal_sessoes(id),
        analise_json TEXT NOT NULL, criada_em TEXT NOT NULL)""")
    conn.execute("""CREATE TABLE mente_canal_licoes (
        id INTEGER PRIMARY KEY AUTOINCREMENT, canal_id TEXT NOT NULL,
        sessao_id TEXT REFERENCES mente_canal_sessoes(id), regra TEXT NOT NULL,
        confianca TEXT NOT NULL CHECK(confianca IN ('baixa','media','alta')),
        amostra INTEGER NOT NULL, videos_json TEXT NOT NULL,
        aplicacoes_json TEXT NOT NULL DEFAULT '[]', criada_em TEXT NOT NULL)""")
    conn.execute("""CREATE TABLE mente_canal_cota (
        id INTEGER PRIMARY KEY AUTOINCREMENT, canal_id TEXT NOT NULL, sessao_id TEXT,
        operacao TEXT NOT NULL, unidades INTEGER NOT NULL, criado_em TEXT NOT NULL)""")
    conn.execute("CREATE INDEX idx_mente_canal_cota_canal ON mente_canal_cota(canal_id, criado_em)")


def _upgrade_v12_to_v13(conn: sqlite3.Connection) -> None:
    """Experimentos da Mente (Fase 3): versões de fluxo, janelas de views e formato dos vídeos."""
    conn.execute("""CREATE TABLE mente_canal_fluxo_versoes (
        canal_id TEXT NOT NULL, fluxo_id TEXT NOT NULL, versao TEXT NOT NULL,
        estado TEXT NOT NULL CHECK(estado IN ('experimental','aprovado','rebaixado')),
        origem TEXT NOT NULL CHECK(origem IN ('embutido','criador','mente')),
        sessao_id TEXT REFERENCES mente_canal_sessoes(id),
        raciocinio TEXT, licoes_json TEXT NOT NULL DEFAULT '[]', base_fluxo_id TEXT,
        criada_em TEXT NOT NULL, decidido_por TEXT, decidido_em TEXT, motivo TEXT,
        PRIMARY KEY (canal_id, fluxo_id, versao))""")
    conn.execute("""CREATE TABLE mente_canal_janelas (
        canal_id TEXT NOT NULL, video_id TEXT NOT NULL,
        janela INTEGER NOT NULL CHECK(janela IN (7,28)),
        views INTEGER, percentual_assistido REAL,
        origem TEXT NOT NULL CHECK(origem IN ('analytics','manual')),
        lido_em TEXT NOT NULL, PRIMARY KEY (canal_id, video_id, janela))""")
    conn.execute("""CREATE TABLE mente_canal_formatos_video (
        canal_id TEXT NOT NULL, video_id TEXT NOT NULL, duracao_s INTEGER,
        formato TEXT NOT NULL CHECK(formato IN ('longo','short')),
        lido_em TEXT NOT NULL, PRIMARY KEY (canal_id, video_id))""")


def _upgrade_v13_to_v14(conn: sqlite3.Connection) -> None:
    """Plano e execução da Mente (Fase 4): aprovação com origem, fila de decisões e publicações."""
    # A aprovação da Mente usa revisão 0 e não pode colidir com a do criador: o UNIQUE de
    # tabela vira índice parcial, o que exige reconstruir a tabela.
    conn.execute("""CREATE TABLE aprovacoes_pauta_nova (
        id TEXT PRIMARY KEY, conta_id TEXT NOT NULL REFERENCES contas(id), canal_id TEXT NOT NULL,
        revisao INTEGER NOT NULL, pauta TEXT NOT NULL, fluxo_id TEXT NOT NULL,
        run_id TEXT NOT NULL REFERENCES runs(id), criada_em TEXT NOT NULL,
        origem TEXT NOT NULL DEFAULT 'criador' CHECK(origem IN ('criador','mente')),
        mente_sessao_id TEXT REFERENCES mente_canal_sessoes(id))""")
    conn.execute("""INSERT INTO aprovacoes_pauta_nova
        (id, conta_id, canal_id, revisao, pauta, fluxo_id, run_id, criada_em)
        SELECT id, conta_id, canal_id, revisao, pauta, fluxo_id, run_id, criada_em FROM aprovacoes_pauta""")
    conn.execute("DROP TABLE aprovacoes_pauta")
    conn.execute("ALTER TABLE aprovacoes_pauta_nova RENAME TO aprovacoes_pauta")
    conn.execute("""CREATE UNIQUE INDEX idx_aprovacoes_pauta_revisao
        ON aprovacoes_pauta(conta_id, canal_id, revisao) WHERE origem='criador'""")
    conn.execute("CREATE INDEX idx_aprovacoes_pauta_run ON aprovacoes_pauta(run_id)")
    conn.execute("""CREATE TABLE mente_canal_decisoes (
        id TEXT PRIMARY KEY, canal_id TEXT NOT NULL,
        tipo TEXT NOT NULL CHECK(tipo IN ('video','promocao','run_reprovada')),
        estado TEXT NOT NULL DEFAULT 'pendente'
            CHECK(estado IN ('pendente','aprovada','recusada','dispensada')),
        run_id TEXT REFERENCES runs(id), fluxo_id TEXT, versao TEXT,
        sessao_id TEXT REFERENCES mente_canal_sessoes(id), titulo TEXT NOT NULL,
        detalhe_json TEXT NOT NULL DEFAULT '{}', motivo TEXT, decidido_por TEXT, decidido_em TEXT,
        criada_em TEXT NOT NULL)""")
    conn.execute("""CREATE UNIQUE INDEX idx_mente_canal_decisoes_run
        ON mente_canal_decisoes(canal_id, tipo, run_id) WHERE run_id IS NOT NULL""")
    conn.execute("""CREATE UNIQUE INDEX idx_mente_canal_decisoes_promocao
        ON mente_canal_decisoes(canal_id, fluxo_id, versao) WHERE tipo='promocao' AND estado='pendente'""")
    conn.execute("""CREATE TABLE mente_canal_publicacoes (
        run_id TEXT PRIMARY KEY REFERENCES runs(id), canal_id TEXT NOT NULL,
        sessao_id TEXT REFERENCES mente_canal_sessoes(id), publicar_em TEXT NOT NULL,
        titulo TEXT NOT NULL, criada_em TEXT NOT NULL)""")


def _upgrade_v14_to_v15(conn: sqlite3.Connection) -> None:
    """Coleta aberta da Mente: heatmap, comentários, demanda e segmentos da transcrição."""
    conn.execute("""CREATE TABLE mente_canal_heatmaps (
        canal_id TEXT NOT NULL, video_id TEXT NOT NULL,
        estado TEXT NOT NULL CHECK (estado IN ('ok','sem_heatmap')),
        pontos_json TEXT, capitulos_json TEXT NOT NULL DEFAULT '[]', coletado_em TEXT NOT NULL,
        PRIMARY KEY (canal_id, video_id))""")
    conn.execute("""CREATE TABLE mente_canal_comentarios (
        canal_id TEXT NOT NULL, video_id TEXT NOT NULL, comentario_id TEXT NOT NULL,
        texto TEXT NOT NULL, curtidas INTEGER NOT NULL DEFAULT 0,
        resposta INTEGER NOT NULL DEFAULT 0, publicado_em TEXT, coletado_em TEXT NOT NULL,
        PRIMARY KEY (canal_id, comentario_id))""")
    conn.execute("""CREATE INDEX idx_mente_canal_comentarios_video
        ON mente_canal_comentarios(canal_id, video_id)""")
    conn.execute("""CREATE TABLE demanda_termos (
        termo TEXT NOT NULL, idioma TEXT NOT NULL, regiao TEXT NOT NULL,
        sugestoes_json TEXT, busca_json TEXT, palavras_chave_json TEXT, coletado_em TEXT NOT NULL,
        PRIMARY KEY (termo, idioma, regiao))""")
    conn.execute("ALTER TABLE mente_canal_transcricoes ADD COLUMN segmentos_json TEXT")


def _upgrade_v15_to_v16(conn: sqlite3.Connection) -> None:
    """Login único: o callback do login também recebe o vínculo do canal.

    `tipo` diz o que fazer com o código; `sessao` é o digest da sessão que pediu o
    vínculo (o callback recusa outra); `verificador` é o PKCE; `canal` é o canal
    esperado numa reconexão.
    """
    existentes = {row[1] for row in conn.execute("PRAGMA table_info(tentativas_oidc)")}
    for coluna in ("tipo TEXT NOT NULL DEFAULT 'sessao'", "canal TEXT", "verificador TEXT",
                   "sessao TEXT"):
        if coluna.split()[0] not in existentes:
            conn.execute(f"ALTER TABLE tentativas_oidc ADD COLUMN {coluna}")


def _upgrade_v16_to_v17(conn: sqlite3.Connection) -> None:
    """Diário de atividades do canal (linha do tempo) e a marca do preenchimento do passado."""
    conn.execute("""CREATE TABLE atividades (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chave TEXT NOT NULL UNIQUE,
        canal_id TEXT NOT NULL,
        tipo TEXT NOT NULL,
        categoria TEXT NOT NULL CHECK(categoria IN
            ('producao','publicacao','mente','decisao','fluxo','estudo')),
        ator TEXT CHECK(ator IN ('criador','mente','sistema')),
        conta_id TEXT, run_id TEXT, sessao_id TEXT, fluxo_id TEXT, versao TEXT,
        titulo TEXT NOT NULL,
        detalhe_json TEXT NOT NULL DEFAULT '{}',
        estado TEXT CHECK(estado IN ('ok','falha','atencao')),
        ocorrido_em TEXT NOT NULL,
        origem TEXT NOT NULL CHECK(origem IN ('ao_vivo','retroativo')))""")
    conn.execute("""CREATE INDEX idx_atividades_canal_tempo
        ON atividades(canal_id, ocorrido_em DESC, id DESC)""")
    conn.execute("""CREATE INDEX idx_atividades_canal_categoria
        ON atividades(canal_id, categoria, ocorrido_em)""")
    conn.execute("CREATE INDEX idx_atividades_run ON atividades(run_id)")
    conn.execute("""CREATE TABLE atividades_retroativas (
        id INTEGER PRIMARY KEY CHECK(id = 1),
        concluido_em TEXT NOT NULL,
        marcos INTEGER NOT NULL)""")


def _upgrade_v17_to_v18(conn: sqlite3.Connection) -> None:
    """Resumo de produção por execução, calculado na leitura e guardado para a análise por fluxo."""
    conn.execute("""CREATE TABLE producao_runs (
        run_id TEXT PRIMARY KEY,
        canal_id TEXT NOT NULL,
        fluxo_id TEXT NOT NULL,
        versao TEXT,
        formato TEXT NOT NULL CHECK(formato IN ('longo','short')),
        autor TEXT NOT NULL CHECK(autor IN ('criador','mente')),
        criado_em TEXT NOT NULL,
        terminou_em TEXT NOT NULL,
        dados_json TEXT NOT NULL,
        calculado_em TEXT NOT NULL)""")
    conn.execute("""CREATE INDEX idx_producao_runs_canal
        ON producao_runs(canal_id, formato, criado_em)""")


def _upgrade_v18_to_v19(conn: sqlite3.Connection) -> None:
    """Métricas por vídeo: dias, retenção, origens de tráfego, estado da coleta e job de relatório."""
    conn.execute("""CREATE TABLE metricas_video_dia (
        canal_id TEXT NOT NULL, video_id TEXT NOT NULL, dia TEXT NOT NULL,
        views INTEGER, views_engajadas INTEGER, minutos INTEGER, duracao_media_s INTEGER,
        percentual_assistido REAL, curtidas INTEGER, comentarios INTEGER, compartilhamentos INTEGER,
        inscritos_ganhos INTEGER, inscritos_perdidos INTEGER,
        impressoes INTEGER, ctr REAL, lido_em TEXT NOT NULL,
        PRIMARY KEY (canal_id, video_id, dia))""")
    conn.execute("""CREATE TABLE retencao_video (
        canal_id TEXT NOT NULL, video_id TEXT NOT NULL,
        ponto INTEGER NOT NULL CHECK(ponto BETWEEN 1 AND 100),
        proporcao REAL, relativa REAL, lido_em TEXT NOT NULL,
        PRIMARY KEY (canal_id, video_id, ponto))""")
    conn.execute("""CREATE TABLE trafego_video (
        canal_id TEXT NOT NULL, video_id TEXT NOT NULL, origem TEXT NOT NULL,
        views INTEGER, minutos INTEGER, inicio TEXT NOT NULL, fim TEXT NOT NULL, lido_em TEXT NOT NULL,
        PRIMARY KEY (canal_id, video_id, origem))""")
    conn.execute("""CREATE TABLE videos_coleta (
        canal_id TEXT NOT NULL, video_id TEXT NOT NULL, dias_lidos_ate TEXT, retencao_abertura REAL,
        retencao_lida_em TEXT, trafego_lido_em TEXT, coletado_em TEXT,
        PRIMARY KEY (canal_id, video_id))""")
    conn.execute("""CREATE TABLE reporting_jobs (
        canal_id TEXT PRIMARY KEY, job_id TEXT NOT NULL, tipo TEXT NOT NULL,
        criado_em TEXT NOT NULL, ultimo_relatorio TEXT)""")
    for coluna in ("views_engajadas", "minutos", "duracao_media_s", "curtidas", "comentarios",
                   "compartilhamentos", "inscritos_ganhos", "inscritos_perdidos"):
        conn.execute(f"ALTER TABLE mente_canal_janelas ADD COLUMN {coluna} INTEGER")


def _upgrade_v19_to_v20(conn: sqlite3.Connection) -> None:
    """Métrica-alvo por versão de fluxo (nula = a do código, se houver)."""
    conn.execute(
        "ALTER TABLE mente_canal_fluxo_versoes ADD COLUMN metrica_alvo TEXT "
        "CHECK(metrica_alvo IS NULL OR metrica_alvo IN "
        "('views_d7','percentual_assistido','retencao_abertura','comentarios_mil','inscritos_mil'))"
    )


def _upgrade_v20_to_v21(conn: sqlite3.Connection) -> None:
    """Provider e modelo de Produção e Mente escolhidos pela tela; a sessão da Mente guarda o que usou."""
    conn.execute("""CREATE TABLE configuracao_modelos (
        escopo TEXT PRIMARY KEY CHECK(escopo IN ('producao','mente')),
        provider TEXT NOT NULL,
        modelo TEXT,
        preco_entrada_usd_mtok REAL CHECK(preco_entrada_usd_mtok IS NULL OR preco_entrada_usd_mtok > 0),
        preco_saida_usd_mtok REAL CHECK(preco_saida_usd_mtok IS NULL OR preco_saida_usd_mtok > 0),
        atualizado_por TEXT NOT NULL,
        atualizado_em TEXT NOT NULL,
        CHECK((preco_entrada_usd_mtok IS NULL) = (preco_saida_usd_mtok IS NULL)))""")
    conn.execute("ALTER TABLE mente_canal_sessoes ADD COLUMN provider TEXT")
    conn.execute("ALTER TABLE mente_canal_sessoes ADD COLUMN preco_entrada_usd_mtok REAL")
    conn.execute("ALTER TABLE mente_canal_sessoes ADD COLUMN preco_saida_usd_mtok REAL")


def _upgrade_v21_to_v22(conn: sqlite3.Connection) -> None:
    """Família de assunto de cada longo, rotulada por modelo e gravada para não rotular de novo."""
    conn.execute("""CREATE TABLE mente_canal_familias (
        canal_id TEXT NOT NULL,
        chave TEXT NOT NULL,
        familia TEXT NOT NULL CHECK(length(familia) BETWEEN 1 AND 80),
        rotulada_em TEXT NOT NULL,
        PRIMARY KEY (canal_id, chave))""")


# Os cinco agentes da Mente, fixos aqui: a migração não pode mudar se o domínio mudar.
_AGENTES_V23 = ("produtor", "shorts", "estudos", "experimentos", "analista")


def _upgrade_v22_to_v23(conn: sqlite3.Connection) -> None:
    """Fila de sessões da Mente por canal e marca diária por agente."""
    lista = ", ".join(f"'{a}'" for a in _AGENTES_V23)
    conn.execute("ALTER TABLE mente_canal_sessoes ADD COLUMN enfileirada_em TEXT")
    # 0 = conversa e pedido do criador; 1 = agente. A fila é `ORDER BY prioridade, ordem_fila`.
    conn.execute("ALTER TABLE mente_canal_sessoes ADD COLUMN prioridade INTEGER NOT NULL DEFAULT 1")
    conn.execute("ALTER TABLE mente_canal_sessoes ADD COLUMN ordem_fila INTEGER")
    conn.execute("ALTER TABLE mente_canal_sessoes ADD COLUMN resultado TEXT")
    conn.execute(
        "UPDATE mente_canal_sessoes SET prioridade=0 WHERE tipo IN ('conversa','pedido_video')"
    )
    conn.execute(
        "CREATE INDEX idx_mente_canal_sessoes_fila "
        "ON mente_canal_sessoes(canal_id, estado, prioridade, ordem_fila)"
    )
    # Uma rodada por agente na fila ou em andamento: o índice fecha a corrida de dois disparos.
    conn.execute(
        "CREATE UNIQUE INDEX idx_mente_canal_agente_unico ON mente_canal_sessoes(canal_id, tipo) "
        f"WHERE estado IN ('na_fila','em_andamento') AND tipo IN ({lista})"
    )
    conn.execute(f"""CREATE TABLE mente_canal_agentes (
        canal_id TEXT NOT NULL,
        agente TEXT NOT NULL CHECK(agente IN ({lista})),
        ligado INTEGER NOT NULL DEFAULT 1 CHECK(ligado IN (0,1)),
        ultimo_dia TEXT,
        PRIMARY KEY (canal_id, agente))""")
    # No dia do deploy os agentes não repetem o ciclo que já rodou.
    for agente in _AGENTES_V23:
        conn.execute(
            "INSERT INTO mente_canal_agentes (canal_id, agente, ligado, ultimo_dia) "
            "SELECT canal_id, ?, 1, ultimo_ciclo_diario FROM mentes_canal",
            (agente,),
        )


def _upgrade_v23_to_v24(conn: sqlite3.Connection) -> None:
    """Quadro de indicações de pauta da Mente."""
    conn.execute("""CREATE TABLE mente_canal_indicacoes (
        id TEXT PRIMARY KEY,
        canal_id TEXT NOT NULL,
        origem TEXT NOT NULL CHECK(origem IN ('estudo','analise','reserva_acervo','criador')),
        estado TEXT NOT NULL CHECK(estado IN ('aberta','usada','reprovada','descartada','vencida')),
        tema TEXT NOT NULL CHECK(length(tema) BETWEEN 1 AND 200),
        tema_chave TEXT NOT NULL,
        titulo TEXT NOT NULL DEFAULT '',
        promessa TEXT NOT NULL DEFAULT '',
        angulo TEXT NOT NULL DEFAULT '',
        eixo TEXT,
        familia TEXT,
        evidencia_json TEXT NOT NULL DEFAULT '{}',
        verificacao_json TEXT,
        verificada_em TEXT,
        novidade_json TEXT,
        julgada_em TEXT,
        sessao_id TEXT,
        agente TEXT,
        pedido_sessao_id TEXT,
        run_id TEXT,
        motivo_codigo TEXT,
        motivo TEXT,
        decidida_por TEXT,
        criada_em TEXT NOT NULL,
        atualizada_em TEXT NOT NULL,
        fechada_em TEXT)""")
    conn.execute(
        "CREATE INDEX idx_mente_canal_indicacoes_estado "
        "ON mente_canal_indicacoes(canal_id, estado, criada_em)"
    )
    # Um tema aberto uma vez só por canal; a indicação do pedido do criador fica de fora.
    conn.execute(
        "CREATE UNIQUE INDEX idx_mente_canal_indicacoes_tema ON mente_canal_indicacoes(canal_id, tema_chave) "
        "WHERE estado='aberta' AND pedido_sessao_id IS NULL"
    )
    conn.execute(
        "CREATE UNIQUE INDEX idx_mente_canal_indicacoes_pedido ON mente_canal_indicacoes(pedido_sessao_id) "
        "WHERE pedido_sessao_id IS NOT NULL"
    )
    conn.execute(
        "CREATE UNIQUE INDEX idx_mente_canal_indicacoes_run ON mente_canal_indicacoes(run_id) "
        "WHERE run_id IS NOT NULL"
    )


def _upgrade_v24_to_v25(conn: sqlite3.Connection) -> None:
    """Agenda de publicação da Mente: interruptor por canal e tentativas por run."""
    # Nasce desligada; o UPSERT de `ativar` não a lista, então reativar não a liga.
    conn.execute(
        "ALTER TABLE mentes_canal ADD COLUMN agenda_ligada INTEGER NOT NULL DEFAULT 0 "
        "CHECK (agenda_ligada IN (0,1))"
    )
    conn.execute("""CREATE TABLE mente_canal_agenda_tentativas (
        run_id TEXT PRIMARY KEY REFERENCES runs(id),
        canal_id TEXT NOT NULL,
        titulo TEXT NOT NULL,
        publicar_em TEXT,
        tentativas INTEGER NOT NULL DEFAULT 1,
        tentada_em TEXT NOT NULL,
        codigo TEXT,
        mensagem TEXT)""")
    conn.execute(
        "CREATE INDEX idx_mente_canal_agenda_tentativas_canal "
        "ON mente_canal_agenda_tentativas(canal_id, tentada_em)"
    )


MIGRATIONS: dict[int, Callable[[sqlite3.Connection], None]] = {
    1: _upgrade_v1_to_v2,
    2: _upgrade_v2_to_v3,
    3: _upgrade_v3_to_v4,
    4: migracao_producao_canal.migrar,
    5: migracao_insights.migrar,
    6: _upgrade_v6_to_v7,
    7: _upgrade_v7_to_v8,
    8: _upgrade_v8_to_v9,
    9: _upgrade_v9_to_v10,
    10: _upgrade_v10_to_v11,
    11: _upgrade_v11_to_v12,
    12: _upgrade_v12_to_v13,
    13: _upgrade_v13_to_v14,
    14: _upgrade_v14_to_v15,
    15: _upgrade_v15_to_v16,
    16: _upgrade_v16_to_v17,
    17: _upgrade_v17_to_v18,
    18: _upgrade_v18_to_v19,
    19: _upgrade_v19_to_v20,
    20: _upgrade_v20_to_v21,
    21: _upgrade_v21_to_v22,
    22: _upgrade_v22_to_v23,
    23: _upgrade_v23_to_v24,
    24: _upgrade_v24_to_v25,
}


def _read_schema_version(conn: sqlite3.Connection) -> int:
    rows = conn.execute("SELECT id, version FROM schema_version ORDER BY id").fetchall()
    if not rows:
        return 0
    if len(rows) > 1:
        raise RuntimeError(
            "Schema incompatível: schema_version deve conter exatamente uma versão; "
            "migração necessária"
        )
    return rows[0][1]


def migrate(db: Database) -> int:
    with db.transaction(immediate=True) as conn:
        _create_v1_if_absent(conn)
        version = _read_schema_version(conn)
        while version < LATEST_SCHEMA_VERSION:
            MIGRATIONS[version](conn)
            version += 1
            conn.execute("UPDATE schema_version SET version = ? WHERE id = 1", (version,))
        if version != LATEST_SCHEMA_VERSION:
            raise RuntimeError(
                "Schema incompatível: migração necessária "
                f"(banco={version}, código={LATEST_SCHEMA_VERSION})"
            )
    return LATEST_SCHEMA_VERSION
