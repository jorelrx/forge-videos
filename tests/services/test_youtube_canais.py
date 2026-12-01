import pytest

from forge.services.youtube import YouTubeError
from forge.services.youtube_canais import canal_de


def test_canal_de_usa_titulo_e_foto():
    canal = canal_de({"id": "UCabc_-1", "titulo": "Canal", "thumbnail": "https://img"})
    assert (canal.id, canal.titulo, canal.thumbnail) == ("UCabc_-1", "Canal", "https://img")
    assert canal_de({"id": "UC1"}).titulo == "UC1"


@pytest.mark.parametrize("canal_id", ["", "../x", "UC1/..", "a b", "x" * 65, None])
def test_id_de_canal_estranho_e_recusado(canal_id):
    # O id vira nome de arquivo e chave de banco.
    with pytest.raises(YouTubeError):
        canal_de({"id": canal_id})
