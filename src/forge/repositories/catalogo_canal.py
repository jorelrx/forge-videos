import base64
import hashlib
import json
from datetime import datetime
from zoneinfo import ZoneInfo

from forge.domain.fluxo_geracao import FLUXO_PADRAO, FLUXOS_INICIAIS
from forge.domain.formato import formato_da_run
from forge.services.publicacao import ler_estado

_PADRAO = next(f for f in FLUXOS_INICIAIS if f.id == FLUXO_PADRAO)


class CursorDesatualizado(ValueError):
    """A página anterior pertencia a uma versão diferente dos resultados."""


def confirmar(conn, raiz, canal, videos):
    por_id = {v["video_id"]: v for v in videos}
    runs = {}
    # Só arquivos de runs registradas com publicação para o vídeo podem estabelecer posse.
    for row in conn.execute("SELECT id FROM runs WHERE canal_id IS NULL OR canal_id=?", (canal,)):
        run_id = row["id"]
        caminho = raiz / run_id
        if caminho.resolve().parent != raiz.resolve():
            continue
        try:
            estado = ler_estado(caminho)
        except (ValueError, OSError):
            # Um sidecar legado ilegível não identifica o vídeo desta run.
            continue
        if (estado and estado.etapa == "concluida" and estado.video_id in por_id
                and estado.canal_id in (None, canal)):
            runs[estado.video_id] = run_id
            conn.execute("UPDATE runs SET canal_id=? WHERE id=? AND canal_id IS NULL", (canal, run_id))
    conn.execute("DELETE FROM catalogo_canal WHERE canal_id=?", (canal,))
    conn.executemany("""INSERT INTO catalogo_canal
        (canal_id,video_id,titulo,thumbnail,publicado_em,run_id,views_total,comentarios_total,curtidas_total)
        VALUES (:canal,:video_id,:titulo,:thumbnail,:publicado_em,:run_id,
                :views_total,:comentarios_total,:curtidas_total)""",
        ({"views_total": None, "comentarios_total": None, "curtidas_total": None,
          **v, "canal": canal, "run_id": runs.get(v["video_id"])} for v in por_id.values()))


def obter(db, canal, video):
    with db.connection() as conn:
        row = conn.execute("SELECT * FROM catalogo_canal WHERE canal_id=? AND video_id=?",
                           (canal, video)).fetchone()
        return dict(row) if row else None


# Fluxo e formato de uma execução, lidos do snapshot gravado; ilegível vale desconhecido (nulo).
def _snapshot(texto):
    try:
        dados = json.loads(texto)
    except (TypeError, ValueError):
        return None
    return dados if isinstance(dados, dict) else None


def _formato_da_execucao(texto):
    dados = _snapshot(texto)
    if dados is None:
        return None
    try:
        return formato_da_run(dados)
    except ValueError:
        return None


def _fluxo_da_execucao(texto, campo):
    dados = _snapshot(texto)
    if dados is None:
        return None
    bruto = dados.get("fluxo_geracao")
    if not isinstance(bruto, dict):  # sem fluxo gravado a execução usou o padrão
        return _PADRAO.id if campo == "id" else _PADRAO.nome
    valor = bruto.get(campo)
    if campo == "nome" and not isinstance(valor, str):
        return next((f.nome for f in FLUXOS_INICIAIS if f.id == bruto.get("id")), None)
    return valor if isinstance(valor, str) else None


# Chave de cada ordem nova: decrescente, valor ausente (sentinela -1) depois de qualquer valor.
_ORDENS_DE_AUDIENCIA = {
    "views_d7": "j.views", "percentual_assistido": "j.percentual_assistido",
    "retencao_abertura": "vc.retencao_abertura", "comentarios": "c.comentarios_total",
}
# Dependem das janelas e da coleta, que mudam sem o catálogo mudar.
_DEPENDEM_DA_COLETA = {"views_d7", "percentual_assistido", "retencao_abertura"}
# O formato do snapshot da execução vence o da tabela, como na coleta e no placar.
_FORMATO = "COALESCE(forge_formato(r.config_snapshot_json), f.formato)"
_FLUXO_ID = "forge_fluxo(r.config_snapshot_json, 'id')"
_JUNTAS = """
    FROM catalogo_canal c
    LEFT JOIN json_each(:views) m ON m.key=c.video_id
    LEFT JOIN runs r ON r.id=c.run_id
    LEFT JOIN mente_canal_formatos_video f ON f.canal_id=c.canal_id AND f.video_id=c.video_id
    LEFT JOIN mente_canal_janelas j ON j.canal_id=c.canal_id AND j.video_id=c.video_id AND j.janela=7
    LEFT JOIN videos_coleta vc ON vc.canal_id=c.canal_id AND vc.video_id=c.video_id"""


def _funcoes(conn):
    conn.create_function("forge_formato", 1, _formato_da_execucao, deterministic=True)
    conn.create_function("forge_fluxo", 2, _fluxo_da_execucao, deterministic=True)


def fluxos_do_catalogo(db, canal):
    """Fluxos com ao menos um vídeo do catálogo ligado a uma execução, para o filtro da lista."""
    with db.connection() as conn:
        _funcoes(conn)
        rows = conn.execute(f"""SELECT DISTINCT {_FLUXO_ID} AS id,
                                       forge_fluxo(r.config_snapshot_json, 'nome') AS nome
                                  FROM catalogo_canal c JOIN runs r ON r.id=c.run_id
                                 WHERE c.canal_id=?""", (canal,)).fetchall()
    return sorted(({"id": r["id"], "nome": r["nome"] or r["id"]} for r in rows if r["id"]),
                  key=lambda f: (f["nome"].casefold(), f["id"]))


def pagina(db, canal, periodo, views, busca, de, ate, ordem, cursor, limite, formato=None, fluxo=None):
    assinatura = hashlib.sha256(json.dumps([canal, periodo, busca.casefold(), str(de), str(ate), ordem,
                                            formato, fluxo]).encode()).hexdigest()
    ultima = None
    versao_cursor = None
    if cursor:
        try:
            partes = json.loads(base64.urlsafe_b64decode(cursor))
            if not isinstance(partes, list) or len(partes) not in (2, 3):
                raise ValueError()
            identidade, ultima = partes[:2]
            if len(partes) == 3:
                versao_cursor = partes[2]
            if (identidade != assinatura or not isinstance(ultima, list) or len(ultima) != 2
                    or not isinstance(ultima[1], str)):
                raise ValueError()
            if ordem == "titulo" and not isinstance(ultima[0], str):
                raise ValueError()
            if ordem != "titulo" and type(ultima[0]) not in (float, int):
                raise ValueError()
        except (ValueError, TypeError, UnicodeError) as exc:
            raise ValueError("Cursor inválido para esta consulta") from exc

    fuso = ZoneInfo("America/Los_Angeles")
    def dia_civil(valor):
        return str(datetime.fromisoformat(valor).astimezone(fuso).date())

    # Todos os critérios crescem; views ausentes vêm depois do zero explícito.
    chave = {"titulo": "casefold(c.titulo)", "resultado": "-coalesce(m.value,-1)",
             "data": "-julianday(c.publicado_em)"}.get(ordem)
    if chave is None:
        chave = f"-COALESCE({_ORDENS_DE_AUDIENCIA[ordem]},-1)"
    views_json = json.dumps(views, sort_keys=True)
    params = dict(canal=canal, views=views_json, busca=busca.casefold(),
                  de=str(de) if de else None, ate=str(ate) if ate else None, limite=limite+1,
                  chave=ultima[0] if ultima else None, id=ultima[1] if ultima else None,
                  formato=formato, fluxo=fluxo)
    with db.transaction() as conn:
        # Qualquer conjunto de escopos pode publicar o catálogo do canal.
        leituras = dict(conn.execute("""SELECT chave, sucesso FROM leituras_canal
                                       WHERE canal_id=? AND tipo='catalogo' AND sucesso IS NOT NULL""", (canal,)))
        ranking = views_json if ordem == "resultado" else None
        coleta = None
        if ordem in _DEPENDEM_DA_COLETA or formato:
            # Carimbo da coleta inteira, não o `coletado_em` de cada vídeo (que muda durante ela).
            coleta = [
                dict(conn.execute("""SELECT chave, sucesso FROM leituras_canal
                                      WHERE canal_id=? AND tipo='metricas' AND sucesso IS NOT NULL""", (canal,))),
                conn.execute("SELECT MAX(lido_em) FROM mente_canal_janelas WHERE canal_id=?", (canal,)).fetchone()[0],
            ]
        versao = hashlib.sha256(json.dumps([leituras, ranking, coleta], sort_keys=True).encode()).hexdigest()
        if cursor and versao_cursor != versao:
            raise CursorDesatualizado()
        conn.create_function("casefold", 1, str.casefold, deterministic=True)
        conn.create_function("dia_civil", 1, dia_civil, deterministic=True)
        _funcoes(conn)
        rows = conn.execute(f"""
            SELECT c.*, m.value AS views, {_FORMATO} AS formato, {_FLUXO_ID} AS fluxo_id,
                   forge_fluxo(r.config_snapshot_json, 'nome') AS fluxo_nome,
                   j.views AS views_d7, j.percentual_assistido AS percentual_assistido,
                   vc.retencao_abertura AS retencao_abertura, {chave} AS criterio
              {_JUNTAS}
             WHERE c.canal_id=:canal AND instr(casefold(c.titulo),:busca)>0
               AND (:de IS NULL OR dia_civil(c.publicado_em)>=:de)
               AND (:ate IS NULL OR dia_civil(c.publicado_em)<=:ate)
               AND (:formato IS NULL OR {_FORMATO}=:formato)
               AND (:fluxo IS NULL OR {_FLUXO_ID}=:fluxo)
               AND (:chave IS NULL OR ({chave},c.video_id)>(:chave,:id))
             ORDER BY criterio, c.video_id LIMIT :limite""", params).fetchall()
    proximo = None
    if len(rows) > limite:
        anterior = rows[limite-1]
        marca = json.dumps([assinatura, [anterior["criterio"], anterior["video_id"]], versao]).encode()
        proximo = base64.urlsafe_b64encode(marca).decode()
    return {"videos": [{k: r[k] for k in r.keys() if k != "criterio"} for r in rows[:limite]],
            "proximo_cursor": proximo}
