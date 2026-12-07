"""Leitura do porquê das execuções da Mente: títulos e referências no texto.

Só lê banco e pastas das execuções; nunca chama YouTube, acervo ou modelo.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from forge.domain.formato import formato_da_run
from forge.domain.fluxo_geracao import FLUXO_PADRAO, FLUXOS_INICIAIS, FluxoGeracao
from forge.domain.mente_canal_experimentos import alvo_efetivo
from forge.infrastructure.logging import get_logger
from forge.repositories.connection import Database
from forge.repositories.mente_canal import MenteRepository
from forge.repositories.mente_canal_experimentos import ExperimentosRepository
from forge.services.artefatos import ler_tese
from forge.services.mente_canal import PEDIDO_COM_TEMA, PEDIDO_TEMA_LIVRE
from forge.services.mente_canal_plano import MARCA_MENTE
from forge.services.publicacao import ler_estado

log = get_logger(__name__)

MAX_REFERENCIAS = 50

_HEX_PREFIXO = re.compile(r"[0-9a-f]{8,12}")
_ID_VIDEO = re.compile(r"[A-Za-z0-9_-]{11}")


def _marcas(n: int) -> str:
    return ",".join("?" * n)


def _titulos_do_catalogo(conn, canal: str, video_ids: Iterable[str]) -> dict[str, str]:
    ids = sorted(set(video_ids))
    if not ids:
        return {}
    linhas = conn.execute(
        f"SELECT video_id, titulo FROM catalogo_canal WHERE canal_id = ? "
        f"AND video_id IN ({_marcas(len(ids))})", (canal, *ids)).fetchall()
    return {r["video_id"]: r["titulo"] for r in linhas if r["titulo"]}


def _titulo_da_pauta(snapshot: str | None) -> str | None:
    try:
        pauta = (json.loads(snapshot or "{}") or {}).get("pauta_aprovada")
    except (ValueError, AttributeError):
        return None
    titulo = pauta.get("titulo") if isinstance(pauta, dict) else None
    return titulo.strip() if isinstance(titulo, str) and titulo.strip() else None


def _titulos(conn, runs_dir: Path, canal: str, run_ids: list[str]) -> dict[str, str]:
    ids = list(dict.fromkeys(run_ids))
    if not ids:
        return {}
    linhas = conn.execute(
        f"SELECT r.id AS id, v.tema AS tema, r.config_snapshot_json AS snap FROM runs r "
        f"JOIN videos v ON v.id = r.video_id WHERE r.canal_id = ? "
        f"AND r.id IN ({_marcas(len(ids))})", (canal, *ids)).fetchall()
    videos: dict[str, str] = {}
    for r in linhas:
        try:
            estado = ler_estado(runs_dir / r["id"])
        except (ValueError, OSError):
            log.warning("mente_porque_publicacao_ilegivel", run_id=r["id"])
            continue
        if estado is not None and estado.etapa == "concluida" and estado.video_id:
            videos[r["id"]] = estado.video_id
    catalogo = _titulos_do_catalogo(conn, canal, videos.values())
    saida: dict[str, str] = {}
    for r in linhas:
        titulo = catalogo.get(videos.get(r["id"], "")) or _titulo_da_pauta(r["snap"])
        saida[r["id"]] = titulo or r["tema"]
    return saida


def titulos_das_execucoes(db: Database, runs_dir: Path, canal: str,
                          run_ids: Iterable[str]) -> dict[str, str]:
    """Título de cada execução do canal: catálogo, senão pauta, senão tema."""
    ids = list(run_ids)
    if not ids:
        return {}
    with db.connection() as conn:
        return _titulos(conn, runs_dir, canal, ids)


def resolver_referencias(db: Database, runs_dir: Path, canal: str, ids: list[str]) -> list[dict]:
    """Resolve ids citados no texto da Mente (run por prefixo ou vídeo do catálogo)."""
    unicos = list(dict.fromkeys(ids))
    achados: dict[str, tuple[str, str]] = {}  # id como veio -> (tipo, id completo)
    with db.connection() as conn:
        for bruto in unicos:
            if len(bruto) == 36:
                linha = conn.execute("SELECT id FROM runs WHERE id = ? AND canal_id = ?",
                                     (bruto, canal)).fetchone()
                if linha:
                    achados[bruto] = ("run", linha["id"])
                continue
            if _HEX_PREFIXO.fullmatch(bruto):
                # Só hex passa pelo filtro: não há curinga de LIKE a escapar.
                linhas = conn.execute(
                    "SELECT id FROM runs WHERE canal_id = ? AND id LIKE ? || '%' LIMIT 2",
                    (canal, bruto)).fetchall()
                if len(linhas) == 1:
                    achados[bruto] = ("run", linhas[0]["id"])
                    continue
                if len(linhas) > 1:
                    continue
            if _ID_VIDEO.fullmatch(bruto):
                achados[bruto] = ("video", bruto)
        titulos = _titulos(conn, runs_dir, canal, [c for t, c in achados.values() if t == "run"])
        catalogo = _titulos_do_catalogo(
            conn, canal, [c for t, c in achados.values() if t == "video"])
    saida = []
    for bruto in unicos:
        if bruto not in achados:
            continue
        tipo, completo = achados[bruto]
        titulo = titulos.get(completo) if tipo == "run" else catalogo.get(completo)
        if titulo is None:
            continue
        saida.append({"id": bruto, "tipo": tipo, "id_completo": completo, "titulo": titulo})
    return saida


ROTULO_SINAL: dict[str, str] = {
    "resumo_canal": "Resumo do canal",
    "listar_videos": "Vídeos do canal",
    "detalhe_video": "Detalhe de vídeo",
    "listar_execucoes": "Execuções",
    "publicacoes_agendadas": "Publicações agendadas",
    "listar_decisoes": "Fila de decisões",
    "calendario": "Calendário",
    "estado_board": "Board",
    "listar_fluxos": "Fluxos",
    "placar_experimentos": "Placar dos experimentos",
    "analise_fluxos": "Análise por fluxo",
    "atualizar_placar": "Números do YouTube",
    "catalogo_acervo": "Catálogo do acervo",
    "estado_variedade": "Estado da variedade",
    "ler_notas": "Notas da Mente",
    "linha_do_tempo": "Linha do tempo",
    "listar_referencias": "Referências",
    "listar_estudos": "Estudos",
    "ler_comentarios": "Comentários",
    "pesquisar_demanda": "Demanda",
    "buscar_videos": "Busca de vídeos",
    "verificar_tema": "Acervo",
    "listar_indicacoes": "Quadro de indicações",
    "propostas_short": "Propostas de Short",
    "estudar_canal": "Estudo de canal",
    "estudar_video": "Estudo de vídeo",
    "buscar_canais": "Busca de canais",
}

# Passos que são a própria ação ou memória da Mente, não sinais que a levaram à escolha.
_NAO_SINAL = {
    "gerar_video", "gravar_nota", "emitir_relatorio", "aprovar_short", "gerar_shorts_derivados",
    "registrar_analise", "registrar_licao", "criar_fluxo", "agendar_publicacao", "propor_promocao",
    "indicar_pauta",
}
_MAX_PASSAGENS = 15
_TRECHO = 300


def _normalizar(texto: object) -> str:
    return " ".join(str(texto or "").split()).casefold()


def _dict(valor: object) -> dict:
    return valor if isinstance(valor, dict) else {}


def _fluxo_da_run(db: Database, canal: str, snapshot: dict) -> dict:
    bruto = snapshot.get("fluxo_geracao")
    if bruto is None:
        fluxo_id = FLUXO_PADRAO
        padrao = next(f for f in FLUXOS_INICIAIS if f.id == FLUXO_PADRAO)
        nome, versao = padrao.nome, padrao.versao
    else:
        try:
            fluxo = FluxoGeracao.model_validate(bruto)
        except ValueError:
            log.warning("mente_porque_fluxo_ilegivel")
            return {"id": None, "nome": None, "versao": None, "estado": None,
                    "metrica_alvo_efetiva": None}
        fluxo_id, nome, versao = fluxo.id, fluxo.nome, fluxo.versao
    linha = ExperimentosRepository(db).versao(canal, fluxo_id, versao)
    return {"id": fluxo_id, "nome": nome, "versao": versao,
            "estado": linha["estado"] if linha else "experimental",
            "metrica_alvo_efetiva": alvo_efetivo(fluxo_id, linha.get("metrica_alvo") if linha else None)}


def _acervo(verificacao: dict | None) -> dict | None:
    if verificacao is None:
        return None
    saida, e = verificacao["saida"], verificacao["entrada"]
    passagens = [p for p in saida.get("passagens") or [] if isinstance(p, dict)]
    livros = saida.get("livros")
    if not isinstance(livros, list):
        # Caminho canônico do acervo começa pelo livro.
        livros = sorted({str(p.get("path", "")).split("/", 1)[0] for p in passagens if p.get("path")})
    consultas = saida.get("consultas") or e.get("consultas") or []
    return {
        "consultas": consultas, "sustentado": saida.get("sustentado"),
        "recebidas": saida.get("recebidas"), "aprovadas": saida.get("aprovadas"),
        "livros": [str(x) for x in livros],
        "passagens": [{"path": p.get("path"), "trecho": str(p.get("trecho") or "")[:_TRECHO]}
                      for p in passagens[:_MAX_PASSAGENS]],
    }


def _acervo_da_indicacao(verificacao: dict | None) -> dict | None:
    """A verificação gravada na indicação, quando a sessão que gerou não verificou o tema."""
    if not isinstance(verificacao, dict):
        return None
    passagens = [p for p in verificacao.get("passagens") or [] if isinstance(p, dict)]
    livros = [str(l["titulo"]) for l in verificacao.get("livros") or [] if isinstance(l, dict) and l.get("titulo")]
    return {
        "consultas": [str(c) for c in verificacao.get("consultas") or []],
        "sustentado": True, "recebidas": None, "aprovadas": len(passagens), "livros": livros,
        "passagens": [{"path": p.get("path"), "trecho": str(p.get("text") or "")[:_TRECHO]}
                      for p in passagens[:_MAX_PASSAGENS]],
    }


def _indicacao(db: Database, runs_dir: Path, canal: str, bruto: Any) -> tuple[dict | None, dict | None]:
    """O item da tela e a linha crua da indicação do snapshot; `(None, None)` sem id ou sem a linha."""
    if not isinstance(bruto, dict) or not isinstance(bruto.get("indicacao_id"), str):
        return None, None
    from forge.repositories.mente_canal_indicacoes import IndicacoesRepository
    from forge.services.mente_canal_indicacoes import indicacoes_para_tela  # tardio: importa deste módulo
    linha = IndicacoesRepository(db).obter(canal, bruto["indicacao_id"])
    if linha is None:
        return None, None
    return indicacoes_para_tela(db, runs_dir, canal, [linha], trava=None)[0], linha


def _licoes(db: Database, canal: str, ids: object) -> list[dict]:
    validos = [i for i in ids if isinstance(i, int) and not isinstance(i, bool)] if isinstance(ids, list) else []
    if not validos:
        return []
    with db.connection() as conn:
        linhas = conn.execute(
            f"SELECT id, regra FROM mente_canal_licoes WHERE canal_id = ? AND id IN ({_marcas(len(validos))})",
            (canal, *validos)).fetchall()
    por_id = {r["id"]: r["regra"] for r in linhas}
    return [{"id": i, "texto": por_id[i]} for i in dict.fromkeys(validos) if i in por_id]


def _sinais(passos: list[dict]) -> list[str]:
    nomes = [p["ferramenta"] for p in passos if p["estado"] == "ok" and p["ferramenta"] not in _NAO_SINAL]
    return list(dict.fromkeys(ROTULO_SINAL.get(n, n) for n in nomes))


def _short(snapshot: dict, titulos: dict[str, str]) -> dict | None:
    proposta = _dict(snapshot.get("proposta_short"))
    if not proposta:
        return None
    origem = snapshot.get("origem_run_id")
    return {"gancho": proposta.get("gancho"), "ideia": proposta.get("ideia"),
            "trecho": _dict(proposta.get("trecho_base")).get("trecho"),
            "origem_run_id": origem, "origem_titulo": titulos.get(origem) if origem else None}


def _tema_do_pedido(texto: object) -> str | None:
    """Tema pedido pelo criador, sem o prefixo fixo da primeira mensagem da sessão."""
    texto = str(texto or "").strip()
    if texto == PEDIDO_TEMA_LIVRE:
        return "tema livre"
    if texto.startswith(PEDIDO_COM_TEMA):
        texto = texto[len(PEDIDO_COM_TEMA):].strip()
    return texto or None


def _numero(v: Any) -> int | float | None:
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _resumo_demanda(bloco: Any, entrada: dict[str, Any]) -> dict[str, Any] | None:
    """Resume o que a coleta aberta gravou; só bloco `ok` conta, e só o que é lido na tela."""
    bloco = _dict(bloco)
    if bloco.get("estado") != "ok":
        return None
    demanda = _dict(bloco.get("demanda"))
    concorrencia = _dict(bloco.get("concorrencia"))
    interrogativas = demanda.get("interrogativas")
    return {
        "termo": str(bloco.get("termo") or entrada.get("termo") or ""),
        "total_sugestoes": _numero(demanda.get("total_sugestoes")),
        "interrogativas": [t for t in interrogativas if isinstance(t, str)][:5]
        if isinstance(interrogativas, list) else [],
        "mediana_views": _numero(concorrencia.get("mediana_views")),
        "videos_concorrentes": _numero(concorrencia.get("total")),
    }


def _texto(valor: Any) -> str | None:
    return valor.strip() if isinstance(valor, str) and valor.strip() else None


def _nomes(valor: Any) -> list[str]:
    return [a.strip() for a in valor if isinstance(a, str) and a.strip()] if isinstance(valor, list) else []


def _travas(bruto: Any) -> dict[str, list[str]] | None:
    """Estado do rodízio no momento da escolha; `None` em run anterior a ele ou dado que não é objeto."""
    if not isinstance(bruto, dict):
        return None
    return {chave: _nomes(bruto.get(chave)) for chave in ("eixos_travados", "autores_travados", "familias_recentes")}


def _variedade(bruto: Any) -> dict[str, Any] | None:
    """Resumo da variedade gravada no snapshot; `None` em run antiga ou dado que não é objeto."""
    if not isinstance(bruto, dict):
        return None
    return {
        "origem": _texto(bruto.get("origem")),
        "eixo": _texto(bruto.get("eixo")),
        "familia": _texto(bruto.get("familia")),
        "autores_principais": _nomes(bruto.get("autores_principais")),
        "novidade": _texto(bruto.get("novidade")),
        "motivo": _texto(bruto.get("motivo")),
        "travas": _travas(bruto.get("travas")),
    }


def porque_da_execucao(db: Database, runs_dir: Path, canal: str, run_id: str) -> dict | None:
    """O que está gravado sobre por que a Mente escolheu esta execução; parte sem dado é `None`."""
    with db.connection() as conn:
        linha = conn.execute("SELECT config_snapshot_json AS snap FROM runs WHERE id = ? AND canal_id = ?",
                             (run_id, canal)).fetchone()
    if linha is None:
        return None
    try:
        snapshot = json.loads(linha["snap"] or "{}")
    except ValueError:
        log.warning("mente_porque_snapshot_ilegivel", run_id=run_id)
        return None
    marca = _dict(snapshot.get(MARCA_MENTE)) if isinstance(snapshot, dict) else {}
    sessao_id = marca.get("sessao_id")
    if not marca or not isinstance(sessao_id, str):
        return None
    sessao = MenteRepository(db).sessao(canal, sessao_id)
    passos = sessao["passos"] if sessao else []
    mensagens = sessao["mensagens"] if sessao else []
    derivado = bool(snapshot.get("proposta_short"))
    ferramenta_origem = "aprovar_short" if derivado else "gerar_video"
    origem = next((p for p in passos if p["ferramenta"] == ferramenta_origem and p["estado"] == "ok"
                   and _dict(p["saida"]).get("run_id") == run_id), None)
    antes = [p for p in passos if origem is not None and p["ordem"] < origem["ordem"]]
    ids_titulo = [run_id] + ([snapshot["origem_run_id"]] if derivado and snapshot.get("origem_run_id") else [])
    titulos = titulos_das_execucoes(db, runs_dir, canal, ids_titulo)

    pauta_bruta = _dict(snapshot.get("pauta_aprovada"))
    pauta = ({k: v for k, v in pauta_bruta.items() if k not in ("aprovacao_id", "revisao")}
             if pauta_bruta and not derivado else None)
    entrada = _dict(origem["entrada"]) if origem and not derivado else {}
    verificacao = None
    if pauta and origem is not None:
        alvo = _normalizar(pauta.get("tema"))
        verificacao = next((p for p in reversed(antes) if p["ferramenta"] == "verificar_tema"
                            and p["estado"] == "ok" and _normalizar(_dict(p["entrada"]).get("tema")) == alvo
                            ), None)
    if verificacao is not None:
        verificacao = {"entrada": _dict(verificacao["entrada"]), "saida": _dict(verificacao["saida"])}
    indicacao, linha_indicacao = _indicacao(db, runs_dir, canal, snapshot.get("variedade")) if not derivado else (None, None)
    acervo = _acervo(verificacao)
    if acervo is None and linha_indicacao is not None:
        acervo = _acervo_da_indicacao(linha_indicacao.get("verificacao"))
    ids_licoes = entrada.get("licoes") if isinstance(entrada.get("licoes"), list) else []
    if linha_indicacao is not None:
        da_evidencia = _dict(linha_indicacao.get("evidencia")).get("licoes")
        ids_licoes = [*ids_licoes, *(da_evidencia if isinstance(da_evidencia, list) else [])]
    pesquisas = [r for r in (_resumo_demanda(_dict(p["saida"]), _dict(p["entrada"]))
                             for p in antes if p["ferramenta"] == "pesquisar_demanda" and p["estado"] == "ok")
                 if r is not None] if not derivado else []
    resumo_verificacao = _resumo_demanda(verificacao["saida"].get("demanda") if verificacao else None, {})
    demanda = ({"verificacao": resumo_verificacao, "pesquisas": pesquisas}
               if resumo_verificacao or pesquisas else None)
    tese_texto, eixo = ler_tese(runs_dir / run_id) if (runs_dir / run_id).is_dir() else (None, None)
    justificativa = entrada.get("justificativa")
    pedido = None
    if sessao and sessao["tipo"] == "pedido_video" and mensagens:
        pedido = _tema_do_pedido(mensagens[0]["texto"])
    return {
        "run_id": run_id,
        "titulo": titulos.get(run_id),
        "formato": snapshot.get("formato") or "longo",
        "sessao": ({"id": sessao["id"], "tipo": sessao["tipo"], "iniciada_em": sessao["iniciada_em"],
                    "pedido": pedido} if sessao else None),
        "pauta": pauta,
        "justificativa": justificativa if isinstance(justificativa, str) and justificativa.strip() else None,
        "licoes": _licoes(db, canal, ids_licoes),
        "fluxo": _fluxo_da_run(db, canal, snapshot),
        "acervo": acervo,
        "variedade": _variedade(snapshot.get("variedade")),
        "indicacao": indicacao,
        "demanda": demanda,
        "sinais": _sinais(antes),
        "tese": {"texto": tese_texto, "eixo": eixo} if tese_texto else None,
        "short": _short(snapshot, titulos) if derivado else None,
    }


_PRODUZINDO = {"queued", "preparing", "running", "pausing", "paused", "validating", "interrupted"}
JANELA_VIDEO_RECENTE = timedelta(days=7)


def _instante(texto: str) -> datetime | None:
    try:
        quando = datetime.fromisoformat(str(texto).replace("Z", "+00:00"))
    except ValueError:
        return None
    return quando


def _situacao(status: str, runs_dir: Path, run_id: str, agora: datetime) -> str:
    if status in _PRODUZINDO:
        return "produzindo"
    if status == "failed":
        return "falhou"
    if status == "cancelled":
        return "cancelado"
    try:
        estado = ler_estado(runs_dir / run_id)
    except (ValueError, OSError):
        log.warning("mente_porque_publicacao_ilegivel", run_id=run_id)
        estado = None
    if estado is None or estado.etapa != "concluida":
        return "pronto"
    if estado.agendamento_cancelado_em:
        return "agendamento_cancelado"
    if estado.publicar_em:
        quando = _instante(estado.publicar_em)
        if quando is not None and quando.tzinfo is not None and quando > agora:
            return "agendado"
    return "publicado"


def video_recente(db: Database, runs_dir: Path, canal: str, agora: datetime) -> dict | None:
    """O vídeo longo mais recente da Mente nos últimos 7 dias, ou `None`."""
    corte = agora - JANELA_VIDEO_RECENTE
    with db.connection() as conn:
        linhas = conn.execute(
            "SELECT id, status, created_at, config_snapshot_json AS snap FROM runs "
            "WHERE canal_id = ? AND created_at >= ? AND config_snapshot_json LIKE ?",
            (canal, corte.astimezone(UTC).isoformat(), f'%"{MARCA_MENTE}"%')).fetchall()
    candidatos = []
    for r in linhas:
        criado = _instante(r["created_at"])
        if criado is None:
            continue
        if criado.tzinfo is None:
            criado = criado.replace(tzinfo=agora.tzinfo)
        try:
            snapshot = json.loads(r["snap"] or "{}")
            if not isinstance(snapshot, dict) or MARCA_MENTE not in snapshot:
                continue
            if formato_da_run(snapshot) != "longo":
                continue
        except ValueError:
            continue
        if criado >= corte:
            candidatos.append((criado, r, snapshot))
    if not candidatos:
        return None
    criado, r, snapshot = max(candidatos, key=lambda c: c[0])
    fluxo = _fluxo_da_run(db, canal, snapshot)
    return {
        "run_id": r["id"],
        "titulo": titulos_das_execucoes(db, runs_dir, canal, [r["id"]]).get(r["id"]),
        "criado_em": r["created_at"],
        "situacao": _situacao(r["status"], runs_dir, r["id"], agora),
        "fluxo": {"id": fluxo["id"], "nome": fluxo["nome"], "estado": fluxo["estado"]},
    }


def videos_das_sessoes(db: Database, runs_dir: Path, canal: str,
                       sessao_ids: list[str]) -> dict[str, list[dict]]:
    """Vídeos que cada sessão gerou (`gerar_video` e `aprovar_short` ok), com título, em lote."""
    saida: dict[str, list[dict]] = {i: [] for i in sessao_ids}
    if not sessao_ids:
        return saida
    with db.connection() as conn:
        linhas = conn.execute(
            f"SELECT sessao_id, saida_json FROM mente_canal_passos WHERE estado = 'ok' "
            f"AND ferramenta IN ('gerar_video', 'aprovar_short') "
            f"AND sessao_id IN ({_marcas(len(sessao_ids))}) ORDER BY ordem",
            tuple(sessao_ids)).fetchall()
    achados: list[tuple[str, str]] = []
    for r in linhas:
        try:
            run_id = _dict(json.loads(r["saida_json"] or "{}")).get("run_id")
        except ValueError:
            continue
        if isinstance(run_id, str) and run_id:
            achados.append((r["sessao_id"], run_id))
    titulos = titulos_das_execucoes(db, runs_dir, canal, [run for _, run in achados])
    for sessao_id, run_id in achados:
        if run_id in titulos and all(v["run_id"] != run_id for v in saida[sessao_id]):
            saida[sessao_id].append({"run_id": run_id, "titulo": titulos[run_id]})
    return saida
