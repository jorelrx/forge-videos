from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from forge.domain.atividade import TIPOS, Marco, instante, ler_instante


def test_tipos_fechados_e_categorias():
    assert len(TIPOS) == 34
    assert TIPOS["video.criado"] == "producao" and TIPOS["shorts.lote_gerado"] == "producao"
    assert TIPOS["pauta.aprovada"] == "producao" and TIPOS["desempenho.registrado"] == "publicacao"
    assert TIPOS["mente.orcamento_esgotado"] == "mente" and TIPOS["decisao.dispensada"] == "decisao"
    assert TIPOS["fluxo.rebaixado"] == "fluxo" and TIPOS["licao.registrada"] == "estudo"


def test_marco_recusa_tipo_desconhecido_titulo_vazio_e_data_sem_fuso():
    quando = datetime(2026, 12, 4, 12, tzinfo=UTC)
    with pytest.raises(ValueError):
        Marco("video.inventado", "r1", "UC1", "x", quando)
    with pytest.raises(ValueError):
        Marco("video.criado", "r1", "UC1", " ", quando)
    with pytest.raises(ValueError):
        Marco("video.criado", "r1", "UC1", "x", datetime(2026, 12, 4, 12))


def test_chave_categoria_e_instante():
    m = Marco("video.criado", "r1", "UC1", "Vídeo longo entrou na fila", datetime(2026, 12, 4, 12, tzinfo=UTC))
    assert m.chave == "video.criado:r1" and m.categoria == "producao"
    assert instante(datetime(2026, 12, 4, 9, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))) == "2026-12-04T12:00:00.000000+00:00"
    assert ler_instante("2026-12-04T12:00:00Z") == ler_instante("2026-12-04T12:00:00.000000+00:00")


def test_instante_sem_fuso_levanta_e_ler_instante_aceita_sem_microssegundos():
    with pytest.raises(ValueError):
        instante(datetime(2026, 12, 4, 12))
    lido = ler_instante("2026-12-04T03:00:00+00:00")
    assert lido == datetime(2026, 12, 4, 3, tzinfo=UTC) and lido.utcoffset().total_seconds() == 0
