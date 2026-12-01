"""O canal do YouTube a que um token pertence.

O Google fixa o canal na tela de consentimento ("Escolha uma conta ou canal") e
o token só vale para ele; por isso o vínculo é por (conta, canal), em
`acesso_canais`. O id vira nome de arquivo e chave de banco: só o alfabeto dos
ids do YouTube passa.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from forge.services.youtube import YouTubeError

_ID_CANAL = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


@dataclass(frozen=True)
class Canal:
    id: str
    titulo: str
    thumbnail: str | None
    padrao: bool

    def para_api(self) -> dict:
        return {"id": self.id, "titulo": self.titulo, "thumbnail": self.thumbnail,
                "padrao": self.padrao}


def canal_de(info: dict) -> Canal:
    """Canal a partir de `YouTubeClient.meu_canal`, recusando id inesperado."""
    canal_id = str(info.get("id") or "")
    if not _ID_CANAL.fullmatch(canal_id):
        raise YouTubeError("YouTube devolveu um id de canal inesperado")
    return Canal(canal_id, str(info.get("titulo") or canal_id), info.get("thumbnail"), True)


__all__ = ["Canal", "canal_de"]
