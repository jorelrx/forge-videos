"""Vínculos confirmados pela API do YouTube: a única credencial de canal do sistema.

Painel, Mente, CLI e sonda de saúde leem daqui. O índice legado
(`<youtube_canais_dir>/canais.json`) não é mais lido.
"""
from dataclasses import dataclass
from pathlib import Path
import os
import shutil
import tempfile
import time
import weakref

from forge.services.youtube import YouTubeAuthError
from forge.services.youtube_auth import ESCOPOS_CANAL, credenciais_google
from forge.services.youtube_canais import Canal


def _utilizavel(credencial, settings) -> bool:
    # Arquivo no disco não basta: um refresh recusado pelo Google (invalid_grant) marca
    # o login como `revogado` e o deixa lá. Sem rede, como `disponivel`.
    if not credencial or not Path(credencial).is_file():
        return False
    return credenciais_google(Path(credencial), settings).disponivel()


def conectado(credencial, escopos: str, settings) -> bool:
    """Credencial utilizável e com todas as permissões do vínculo (`ESCOPOS_CANAL`)."""
    return set(ESCOPOS_CANAL) <= set((escopos or "").split()) and _utilizavel(credencial, settings)


@dataclass(frozen=True)
class Vinculo:
    canal_id: str
    titulo: str
    credencial: Path | None
    conectado: bool


def vinculos_da_instalacao(db, settings) -> list[Vinculo]:
    """Um vínculo por canal, de qualquer conta: o que a CLI e a saúde enxergam.

    Com o mesmo canal ligado a mais de uma conta, vale o vínculo utilizável mais
    recente (arquivo modificado por último, que é também o último renovado).
    """
    with db.connection() as conn:
        rows = conn.execute("SELECT canal_id,titulo,credencial,escopos FROM acesso_canais").fetchall()
    por_canal: dict[str, Vinculo] = {}
    recencia: dict[str, float] = {}
    for r in rows:
        ok = conectado(r["credencial"], r["escopos"], settings)
        quando = Path(r["credencial"]).stat().st_mtime if ok else -1.0
        if r["canal_id"] not in por_canal or quando > recencia[r["canal_id"]]:
            por_canal[r["canal_id"]] = Vinculo(r["canal_id"], r["titulo"],
                                               Path(r["credencial"]) if r["credencial"] else None, ok)
            recencia[r["canal_id"]] = quando
    return [por_canal[c] for c in sorted(por_canal)]


def vinculos_instalados(settings, *, migrar: bool = True) -> list[Vinculo]:
    """`vinculos_da_instalacao` sobre o banco do Studio; sem banco, nenhum.

    `migrar=False` só lê (sonda de saúde): migrar abre transação de escrita e
    esperaria a trava do worker a cada consulta do painel.
    """
    from forge.repositories.connection import Database
    from forge.repositories.schema import init_db

    if not Path(settings.studio_db_path).is_file():
        return []
    db = Database(settings.studio_db_path)
    if migrar:
        init_db(db)
    return vinculos_da_instalacao(db, settings)


class AcessoCanais:
    def __init__(self, db, conta_id, settings):
        self.db = db
        self.conta_id = conta_id
        self.settings = settings

    def painel(self):
        with self.db.connection() as conn:
            rows = conn.execute("""SELECT a.*,c.ultimo_canal_id FROM acesso_canais a
                JOIN contas c ON c.id=a.conta_id WHERE conta_id=? ORDER BY titulo,canal_id""",
                (self.conta_id,)).fetchall()
        canais = [{"id": r["canal_id"], "titulo": r["titulo"], "thumbnail": r["thumbnail"],
                   "conectado": conectado(r["credencial"], r["escopos"], self.settings),
                   "padrao": r["ultimo_canal_id"] == r["canal_id"]} for r in rows]
        return {"canais": canais, "ultimo_canal_id": next((c["id"] for c in canais if c["padrao"]), None)}

    def escopos(self, canal_id) -> set[str]:
        """Permissões já concedidas a este vínculo; vazio se ele não existe."""
        with self.db.connection() as conn:
            row = conn.execute("SELECT escopos FROM acesso_canais WHERE conta_id=? AND canal_id=?",
                               (self.conta_id, canal_id)).fetchone()
        return set(row["escopos"].split()) if row else set()

    def listar(self):
        return [Canal(c["id"], c["titulo"], c["thumbnail"], c["padrao"])
                for c in self.painel()["canais"] if c["conectado"]]

    def padrao(self):
        return self.painel()["ultimo_canal_id"]

    def titulo(self, canal_id):
        return next((c["titulo"] for c in self.painel()["canais"] if c["id"] == canal_id), None)

    def credenciais(self, canal_id):
        # O upload possui seu snapshot até a thread terminar, inclusive após desconexão.
        with self.db.transaction(immediate=True) as conn:
            row = conn.execute("SELECT credencial FROM acesso_canais WHERE conta_id=? AND canal_id=?",
                               (self.conta_id, canal_id)).fetchone()
            if not row or not row[0] or not Path(row[0]).is_file():
                raise KeyError(canal_id)
            pasta = tempfile.TemporaryDirectory(prefix="forge-upload-")
            path = Path(pasta.name) / "token.json"
            try:
                shutil.copyfile(row[0], path)
                path.chmod(0o600)
            except BaseException:
                pasta.cleanup()
                raise
        credenciais = credenciais_google(path, self.settings)
        credenciais.liberar = weakref.finalize(credenciais, pasta.cleanup)
        viva = Path(row[0])
        credenciais.ao_revogar = lambda: credenciais_google(viva, self.settings).marcar_revogado()
        return credenciais

    def _descartar(self, conn, anterior):
        if anterior and not conn.execute("SELECT 1 FROM acesso_canais WHERE credencial=?", (anterior,)).fetchone():
            path = Path(anterior)
            if path.parent == Path(self.settings.youtube_canais_dir).resolve() / "vinculos":
                path.unlink(missing_ok=True)

    def vincular(self, tmp, canal, escopos, sessao_digest, esperado, prazo):
        pasta = Path(self.settings.youtube_canais_dir).resolve() / "vinculos"
        pasta.mkdir(parents=True, exist_ok=True)
        destino = pasta / tmp.name
        with self.db.transaction(immediate=True) as conn:
            agora = time.time()
            sessao = conn.execute("""SELECT 1 FROM sessoes WHERE digest=? AND conta_id=?
                AND expira>? AND revogada=0""", (sessao_digest, self.conta_id, agora)).fetchone()
            anterior = conn.execute("SELECT credencial,escopos FROM acesso_canais WHERE conta_id=? AND canal_id=?",
                                    (self.conta_id, canal.id)).fetchone()
            if (not sessao or agora >= prazo or esperado and (canal.id != esperado or not anterior)):
                raise YouTubeAuthError("Autorização expirada ou canal diferente")
            if anterior and not set(anterior["escopos"].split()).issubset(escopos):
                raise YouTubeAuthError("Permissões anteriores não concedidas. A conexão anterior foi preservada.")
            os.replace(tmp, destino)
            try:
                conn.execute("""INSERT INTO acesso_canais(conta_id,canal_id,titulo,thumbnail,credencial,escopos)
                    VALUES(?,?,?,?,?,?) ON CONFLICT(conta_id,canal_id) DO UPDATE SET titulo=excluded.titulo,
                    thumbnail=excluded.thumbnail,credencial=excluded.credencial,escopos=excluded.escopos""",
                    (self.conta_id, canal.id, canal.titulo, canal.thumbnail, str(destino), " ".join(sorted(escopos))))
                conn.execute("UPDATE contas SET ultimo_canal_id=coalesce(ultimo_canal_id,?) WHERE id=?",
                             (canal.id, self.conta_id))
            except BaseException:
                destino.unlink(missing_ok=True)
                raise
        if anterior:
            with self.db.transaction(immediate=True) as conn:
                self._descartar(conn, anterior["credencial"])

    def desconectar(self, canal_id):
        with self.db.transaction(immediate=True) as conn:
            row = conn.execute("DELETE FROM acesso_canais WHERE conta_id=? AND canal_id=? RETURNING credencial",
                               (self.conta_id, canal_id)).fetchone()
            if row is None:
                raise KeyError(canal_id)
            conn.execute("UPDATE contas SET ultimo_canal_id=NULL WHERE id=? AND ultimo_canal_id=?",
                         (self.conta_id, canal_id))
        with self.db.transaction(immediate=True) as conn:
            self._descartar(conn, row[0])
