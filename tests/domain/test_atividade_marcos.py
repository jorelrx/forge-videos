from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from forge.domain.atividade import (
    MARCA_MENTE_NO_SNAPSHOT,
    ROTULO_ETAPA,
    ROTULO_SESSAO,
    ator_da_execucao,
    duracao_curta,
    fluxo_da_execucao,
    marco_agendamento_cancelado,
    marco_decisao_criada,
    marco_decisao_resolvida,
    marco_desempenho_registrado,
    marco_etapa_refeita,
    marco_fluxo_criado,
    marco_fluxo_decidido,
    marco_licao,
    marco_lote_shorts,
    marco_mente_estado,
    marco_pauta_aprovada,
    marco_proposta_short,
    marco_publicacao_concluida,
    marco_publicacao_falhou,
    marco_referencia,
    marco_sessao_mente,
    marco_video_cancelado,
    marco_video_concluido,
    marco_video_criado,
    marco_video_editado,
    marco_video_falhou,
    nome_do_formato,
    sessao_da_execucao,
)

SNAP_MENTE = {"mente_canal": {"sessao_id": "s1"}, "fluxo_geracao": {"id": "comentarios", "nome": "Comentários"}}
Q = datetime(2026, 12, 4, 14, 0, tzinfo=UTC)
QI = "2026-12-04T14:00:00.000000+00:00"


def test_video_criado_pela_mente_num_short():
    m = marco_video_criado("r1", "UC1", "Tema X", {**SNAP_MENTE, "formato": "short", "proposta_short": {}}, Q)
    assert (m.chave, m.titulo, m.ator, m.sessao_id, m.fluxo_id) == ("video.criado:r1", "Short entrou na fila", "mente", "s1", "comentarios")
    assert m.detalhe["texto"] == "Tema X" and m.detalhe["notas"] == ["fluxo Comentários"] and m.detalhe["via"] == "short_derivado"
    assert m.detalhe["formato"] == "short" and m.estado is None and m.run_id == "r1" and m.origem == "ao_vivo"


def test_video_criado_via_pauta_e_direto_com_conta():
    m = marco_video_criado("r1", "UC1", "T", {"pauta_aprovada": {}}, Q, conta_id="c1", origem="retroativo")
    assert m.detalhe["via"] == "pauta" and m.conta_id == "c1" and m.origem == "retroativo" and m.ator == "criador"
    assert marco_video_criado("r1", "UC1", "T", {}, Q).detalhe["via"] == "direto"


def test_video_concluido_leva_o_instante_na_chave():
    m = marco_video_concluido("r1", "UC1", "Tema", {}, Q)
    assert m.chave == f"video.concluido:r1:{QI}"
    assert m.titulo == "Vídeo longo concluído" and m.estado == "ok" and m.ator == "criador"
    assert m.detalhe["notas"] == ["fluxo Padrão"] and m.detalhe["texto"] == "Tema" and m.fluxo_id == "padrao"


def test_video_falhou_no_roteiro():
    m = marco_video_falhou("r1", "UC1", "Tema", SNAP_MENTE, "roteiro", "quality_gate_failed", "reprovado no gate", Q)
    assert m.titulo == "Vídeo longo falhou em roteiro" and m.estado == "falha" and m.detalhe["etapa"] == "roteiro"
    assert m.chave == f"video.falhou:r1:{QI}" and m.ator == "mente" and m.detalhe["codigo"] == "quality_gate_failed"
    assert m.detalhe["notas"] == ["fluxo Comentários", "reprovado no gate"]


def test_video_falhou_sem_etapa_e_mensagem_longa():
    m = marco_video_falhou("r1", "UC1", "Tema", {}, None, "x", "a" * 300, Q)
    assert m.titulo == "Vídeo longo falhou"
    assert len(m.detalhe["notas"][1]) == 120 and m.detalhe["notas"][1].endswith("…")
    m2 = marco_video_falhou("r1", "UC1", "Tema", {}, "plano_midia", "x", "", Q)
    assert m2.titulo == "Vídeo longo falhou em plano de mídia" and m2.detalhe["notas"] == ["fluxo Padrão"]


def test_video_cancelado():
    m = marco_video_cancelado("r1", "UC1", "Tema", {"formato": "short"}, Q, conta_id="c1")
    assert (m.chave, m.titulo, m.estado, m.ator, m.conta_id) == (
        "video.cancelado:r1", "Short cancelado por conflito de pauta", "atencao", "criador", "c1")
    assert m.detalhe["texto"] == "Tema" and m.detalhe["notas"] == []


def test_video_editado():
    m = marco_video_editado("cmd1", "r1", "UC1", "Tema", SNAP_MENTE, {"legenda": 4, "cauda_final": 5, "imagens": 3}, Q, conta_id="c1")
    assert m.chave == "video.editado:cmd1" and m.titulo == "Vídeo longo editado" and m.ator == "criador"
    assert m.detalhe["notas"] == ["legenda", "cauda final", "3 imagens"]
    assert m.detalhe["mudou"] == {"legenda": 4, "cauda_final": 5, "imagens": 3} and m.detalhe["texto"] == "Tema"
    assert m.sessao_id == "s1" and m.fluxo_id == "comentarios"


def test_etapa_refeita():
    m = marco_etapa_refeita("cmd1", "r1", "UC1", "Tema", {}, "audio", Q)
    assert m.chave == "etapa.refeita:cmd1" and m.titulo == "Etapa áudio refeita" and m.detalhe["etapa"] == "audio"
    assert m.detalhe["texto"] == "Tema" and m.ator == "criador" and m.estado is None


def test_publicacao_agendada_usa_o_fuso_do_criador():
    m = marco_publicacao_concluida("r1", "UC1", "vid", "Título", {"formato": "short"}, "2026-12-03T23:00:00Z", Q,
                                   ZoneInfo("America/Sao_Paulo"), ator="criador", conta_id="c1")
    assert m.tipo == "publicacao.agendada" and m.titulo == "Short agendado para 03/12 às 20:00" and m.chave == "publicacao.agendada:r1:vid"
    assert m.estado == "ok" and m.ator == "criador" and m.conta_id == "c1"
    assert m.detalhe["texto"] == "Título" and m.detalhe["video_id"] == "vid" and m.detalhe["publicar_em"] == "2026-12-03T23:00:00Z"


def test_publicacao_enviada_sem_data():
    m = marco_publicacao_concluida("r1", "UC1", "vid", "T", {}, None, Q, ZoneInfo("UTC"))
    assert m.tipo == "publicacao.enviada" and m.titulo == "Vídeo longo enviado ao YouTube, privado"
    assert m.chave == "publicacao.enviada:r1:vid" and m.ator is None


def test_publicacao_agendada_sem_a_data_original():
    m = marco_publicacao_concluida("r1", "UC1", "vid", "T", {}, None, Q, ZoneInfo("UTC"), foi_agendada=True)
    assert m.tipo == "publicacao.agendada" and m.titulo == "Vídeo longo agendado no YouTube"


def test_publicacao_falhou():
    m = marco_publicacao_falhou("r1", "UC1", "Título", {"formato": "short"}, "quota", "e" * 200, Q, ator="mente")
    assert m.chave == f"publicacao.falhou:r1:{QI}" and m.titulo == "Envio ao YouTube falhou"
    assert m.estado == "falha" and m.ator == "mente" and m.detalhe["texto"] == "Título"
    assert len(m.detalhe["notas"][0]) == 120 and m.detalhe["codigo"] == "quota"


def test_agendamento_cancelado():
    m = marco_agendamento_cancelado("ev9", "r1", "UC1", "vid", None, "2026-12-10T12:00:00Z", Q, "c1")
    assert (m.chave, m.titulo, m.estado, m.ator, m.conta_id) == (
        "publicacao.agendamento_cancelado:ev9", "Agendamento cancelado", "atencao", "criador", "c1")
    assert m.detalhe["texto"] is None and m.detalhe["video_id"] == "vid" and m.detalhe["publicar_em"] == "2026-12-10T12:00:00Z"


def test_desempenho_registrado():
    m = marco_desempenho_registrado("r1", "UC1", "vid", "Título", 7, 12345, Q, "c1")
    assert m.chave == f"desempenho.registrado:r1:7:{QI}" and m.titulo == "Desempenho de 7 dias registrado"
    assert m.detalhe["texto"] == "Título" and m.detalhe["notas"] == ["12.345 views"]
    assert m.detalhe["janela"] == 7 and m.detalhe["visualizacoes"] == 12345 and m.ator == "criador"


def test_lote_de_shorts_singular_plural_e_falha():
    m = marco_lote_shorts("l1", "r1", "UC1", "Tema", [1, 2, 3], None, Q)
    assert (m.tipo, m.chave, m.titulo, m.estado, m.ator) == ("shorts.lote_gerado", "shorts.lote_gerado:l1", "3 propostas de Short geradas", "ok", None)
    assert m.detalhe["texto"] == "Tema" and m.detalhe["propostas"] == 3 and m.detalhe["notas"] == []
    assert marco_lote_shorts("l1", "r1", "UC1", "Tema", [1], None, Q).titulo == "1 proposta de Short gerada"
    f = marco_lote_shorts("l2", "r1", "UC1", "Tema", [], "modelo caiu", Q)
    assert f.tipo == "shorts.lote_falhou" and f.titulo == "Geração de propostas de Short falhou"
    assert f.estado == "falha" and f.detalhe["notas"] == ["modelo caiu"] and f.run_id == "r1"


def test_proposta_short():
    a = marco_proposta_short("p1", True, "r1", "UC1", "Gancho", Q, "mente")
    assert (a.tipo, a.chave, a.titulo, a.ator) == ("shorts.proposta_aprovada", "shorts.proposta_aprovada:p1", "Proposta de Short aprovada", "mente")
    d = marco_proposta_short("p1", False, "r1", "UC1", "Gancho", Q, "criador", conta_id="c1")
    assert d.tipo == "shorts.proposta_descartada" and d.titulo == "Proposta de Short descartada" and d.detalhe["texto"] == "Gancho"
    assert d.conta_id == "c1" and d.run_id == "r1"


def test_pauta_aprovada():
    m = marco_pauta_aprovada("ap1", "r1", "UC1", "Pauta X", "comentarios", Q, "mente", sessao_id="s1")
    assert (m.chave, m.titulo, m.ator, m.sessao_id, m.fluxo_id) == ("pauta.aprovada:ap1", "Pauta aprovada", "mente", "s1", "comentarios")
    assert m.detalhe["texto"] == "Pauta X" and m.run_id == "r1"


def test_mente_estado():
    m = marco_mente_estado("e1", "ativar", "UC1", "c1", Q)
    assert (m.tipo, m.chave, m.titulo, m.ator, m.conta_id) == ("mente.ativada", "mente.ativada:e1", "Mente ativada", "criador", "c1")
    assert marco_mente_estado("e2", "pausar", "UC1", "c1", Q).titulo == "Mente pausada"
    assert marco_mente_estado("e3", "retomar", "UC1", "c1", Q).tipo == "mente.retomada"
    assert m.detalhe["texto"] is None and m.detalhe["notas"] == []


def test_sessao_orcamento_esgotado():
    ini = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
    fim = datetime(2026, 12, 4, 9, 3, 37, tzinfo=UTC)
    m = marco_sessao_mente("s1", "UC1", "ciclo_diario", "orcamento_esgotado", "c1", 21, 0.94, ini, fim, "orcamento", None)
    assert m.tipo == "mente.orcamento_esgotado" and m.titulo == "Ciclo diário parou: orçamento esgotado"
    assert m.estado == "atencao" and m.ator == "mente" and m.chave == "mente.orcamento_esgotado:s1"
    assert m.detalhe["notas"] == ["21 ferramentas usadas", "US$ 0,94", "3 min 37 s"]
    assert m.sessao_id == "s1" and m.detalhe["tipo"] == "ciclo_diario" and m.detalhe["erro_codigo"] == "orcamento"


def test_sessao_concluida_e_falhou():
    ini = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
    c = marco_sessao_mente("s1", "UC1", "pedido_video", "concluida", None, 3, None, ini, ini.replace(minute=46), None, None)
    assert c.tipo == "mente.sessao_concluida" and c.titulo == "Pedido de vídeo concluído" and c.estado == "ok"
    assert c.detalhe["notas"] == ["3 ferramentas usadas", "46 min"] and c.detalhe["texto"] is None
    f = marco_sessao_mente("s2", "UC1", "ciclo_semanal", "falhou", None, 0, 0.5, ini, None, "interrompida", "x" * 300)
    assert f.tipo == "mente.sessao_falhou" and f.titulo == "Ciclo semanal falhou" and f.estado == "falha"
    assert len(f.detalhe["texto"]) == 120 and f.detalhe["notas"] == ["0 ferramentas usadas", "US$ 0,50"]


def test_marco_de_sessao_diz_o_agente():
    ini = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
    c = marco_sessao_mente("s1", "UC1", "produtor", "concluida", None, 3, None, ini, ini, None, None)
    assert c.titulo == "Produtor concluído" and c.tipo == "mente.sessao_concluida"
    f = marco_sessao_mente("s2", "UC1", "analista", "falhou", None, 1, None, ini, ini, "sem_relatorio", None)
    assert f.titulo == "Analista falhou"
    assert marco_sessao_mente("s3", "UC1", "estudos", "orcamento_esgotado", None, 1, None, ini, ini,
                              "ferramentas", None).titulo == "Estudos parou: orçamento esgotado"


def test_sessao_conversa_nao_vira_marco():
    ini = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
    assert marco_sessao_mente("s1", "UC1", "conversa", "concluida", None, 1, 0.1, ini, ini, None, None) is None
    assert marco_sessao_mente("s1", "UC1", "ciclo_diario", "pausada", None, 1, 0.1, ini, ini, None, None) is None


def test_decisao_criada_e_resolvida_por_tipo():
    c = marco_decisao_criada("d1", "UC1", "video", "Vídeo A", Q, run_id="r1", fluxo_id="comentarios", versao="abc", sessao_id="s1")
    assert (c.chave, c.titulo, c.estado, c.ator) == ("decisao.criada:d1", "Vídeo aguarda aprovação para publicar", "atencao", "sistema")
    assert c.detalhe["texto"] == "Vídeo A" and c.detalhe["tipo_decisao"] == "video" and c.versao == "abc" and c.sessao_id == "s1"
    p = marco_decisao_criada("d2", "UC1", "promocao", "Fluxo B", Q)
    assert p.titulo == "Promoção de fluxo proposta" and p.ator == "mente"
    assert marco_decisao_criada("d3", "UC1", "run_reprovada", "R", Q).titulo == "Aviso de vídeo reprovado"
    titulos = {
        ("video", "aprovada"): ("decisao.aprovada", "Vídeo aprovado para publicação"),
        ("video", "recusada"): ("decisao.recusada", "Vídeo recusado para publicação"),
        ("promocao", "aprovada"): ("decisao.aprovada", "Promoção de fluxo aprovada"),
        ("promocao", "recusada"): ("decisao.recusada", "Promoção de fluxo recusada"),
        ("run_reprovada", "dispensada"): ("decisao.dispensada", "Aviso de vídeo reprovado dispensado"),
    }
    for (tipo, res), (tm, titulo) in titulos.items():
        m = marco_decisao_resolvida("d1", "UC1", tipo, res, "Tít", "porque", "c1", Q, run_id="r1")
        assert (m.tipo, m.titulo, m.ator, m.conta_id, m.estado) == (tm, titulo, "criador", "c1", None)
        assert m.detalhe["texto"] == "Tít" and m.detalhe["notas"] == ["porque"] and m.chave == f"{tm}:d1"
    # par fora da tabela ou tipo desconhecido: título genérico, nunca levanta
    assert marco_decisao_resolvida("d1", "UC1", "video", "dispensada", "T", None, "c1", Q).titulo == "Decisão dispensada"
    assert marco_decisao_resolvida("d1", "UC1", "novo", "aprovada", "T", None, "c1", Q).titulo == "Decisão aprovada"
    assert marco_decisao_resolvida("d1", "UC1", "novo", "recusada", "T", None, "c1", Q).titulo == "Decisão recusada"
    assert marco_decisao_criada("d1", "UC1", "novo", "T", Q).titulo == "Decisão registrada"
    with pytest.raises(ValueError):
        marco_decisao_resolvida("d1", "UC1", "video", "talvez", "T", None, "c1", Q)


def test_fluxo_criado_e_decidido():
    c = marco_fluxo_criado("UC1", "meu-fluxo", "v1", "Meu fluxo", Q, "mente", sessao_id="s1")
    assert (c.chave, c.titulo, c.ator, c.fluxo_id, c.versao, c.sessao_id) == ("fluxo.criado:UC1:meu-fluxo", "Fluxo criado", "mente", "meu-fluxo", "v1", "s1")
    assert c.detalhe["texto"] == "Meu fluxo"
    a = marco_fluxo_decidido("ev1", "UC1", "meu-fluxo", "v1", "Meu fluxo", True, "ok", "c1", Q)
    assert (a.tipo, a.chave, a.titulo, a.estado, a.ator) == ("fluxo.aprovado", "fluxo.aprovado:ev1", "Fluxo aprovado", "ok", "criador")
    assert a.detalhe["texto"] == "Meu fluxo" and a.detalhe["notas"] == ["ok"] and a.versao == "v1"
    r = marco_fluxo_decidido("ev2", "UC1", "meu-fluxo", "v1", None, False, None, "c1", Q)
    assert (r.tipo, r.titulo, r.estado) == ("fluxo.rebaixado", "Fluxo rebaixado", "atencao")
    assert r.detalhe["texto"] == "meu-fluxo" and r.detalhe["notas"] == []


def test_referencia():
    m = marco_referencia("ev1", "adicionada", "UC1", "UCref", "Canal Y", "c1", Q)
    assert (m.tipo, m.chave, m.titulo, m.ator) == ("referencia.adicionada", "referencia.adicionada:ev1", "Canal de referência adicionado", "criador")
    assert m.detalhe["texto"] == "Canal Y" and m.detalhe["ref_canal_id"] == "UCref"
    assert marco_referencia("ev1", "aceita", "UC1", "UCref", None, "c1", Q).titulo == "Canal de referência aceito"
    assert marco_referencia("ev1", "descartada", "UC1", "UCref", None, "c1", Q).titulo == "Canal de referência descartado"
    r = marco_referencia("ev1", "removida", "UC1", "UCref", None, "c1", Q)
    assert r.titulo == "Canal de referência removido" and r.detalhe["texto"] == "UCref"


def test_licao():
    m = marco_licao("l1", "UC1", "s1", "Regra X", "media", 4, Q)
    assert (m.chave, m.titulo, m.ator, m.sessao_id) == ("licao.registrada:l1", "Lição registrada", "mente", "s1")
    assert m.detalhe["texto"] == "Regra X" and m.detalhe["notas"] == ["confiança media", "4 vídeos"]
    assert m.detalhe["confianca"] == "media" and m.detalhe["amostra"] == 4


def test_texto_de_fora_e_cortado_em_200():
    m = marco_video_criado("r1", "UC1", "t" * 500, {}, Q)
    assert len(m.detalhe["texto"]) == 200 and m.detalhe["texto"].endswith("…")


def test_duracao_curta():
    assert duracao_curta(42) == "42 s"
    assert duracao_curta(236) == "3 min 56 s"
    assert duracao_curta(2760) == "46 min"
    assert duracao_curta(7080) == "1 h 58 min"
    assert duracao_curta(180) == "3 min" and duracao_curta(7200) == "2 h"


def test_marca_da_mente_e_a_mesma_do_servico():
    from forge.services.mente_canal_plano import MARCA_MENTE

    assert MARCA_MENTE_NO_SNAPSHOT == MARCA_MENTE


def test_acao_desconhecida_levanta():
    with pytest.raises(ValueError):
        marco_mente_estado("e1", "apagar", "UC1", "c1", Q)
    with pytest.raises(ValueError):
        marco_referencia("e1", "x", "UC1", "UCref", None, "c1", Q)


def test_ajudantes_do_snapshot():
    assert ator_da_execucao(SNAP_MENTE) == "mente" and ator_da_execucao({}) == "criador"
    assert sessao_da_execucao(SNAP_MENTE) == "s1" and sessao_da_execucao({}) is None
    assert sessao_da_execucao({"mente_canal": "lixo"}) is None
    assert fluxo_da_execucao({}) == ("padrao", None, "Padrão")
    assert fluxo_da_execucao({"fluxo_geracao": "lixo"}) == ("padrao", None, "Padrão")
    assert fluxo_da_execucao(SNAP_MENTE) == ("comentarios", None, "Comentários")
    from forge.domain.fluxo_geracao import versao_fluxo

    snap = {"fluxo_geracao": {"id": "x", "nome": "X", "instrucoes": "faça"}}
    assert fluxo_da_execucao(snap) == ("x", versao_fluxo("faça"), "X")


def test_formato_desconhecido_nao_derruba():
    assert nome_do_formato({}) == "Vídeo longo" and nome_do_formato({"formato": "short"}) == "Short"
    assert nome_do_formato({"formato": "podcast"}) == "Vídeo longo"
    assert marco_video_criado("r1", "UC1", "T", {"formato": "podcast"}, Q).titulo == "Vídeo longo entrou na fila"


def test_rotulos():
    assert ROTULO_ETAPA["roteiro"] == "roteiro" and ROTULO_ETAPA["plano_midia"] == "plano de mídia"
    assert ROTULO_SESSAO["pedido_video"] == "Pedido de vídeo"


def test_video_editado_com_as_chaves_reais_do_editar_run():
    mudou = {"palavras_legenda": 4, "cauda_final_segundos": 5, "beats": ["b1", "b2", "b3"]}
    m = marco_video_editado("cmd1", "r1", "UC1", "Tema", {}, mudou, Q)
    assert m.detalhe["notas"] == ["legenda", "cauda final", "3 imagens"] and m.detalhe["mudou"] == mudou
    assert marco_video_editado("cmd1", "r1", "UC1", "T", {}, {"beats": ["b1"]}, Q).detalhe["notas"] == ["1 imagem"]
    assert marco_video_editado("cmd1", "r1", "UC1", "T", {}, {"imagens": ["b1"]}, Q).detalhe["notas"] == ["1 imagem"]


def test_plurais_com_contagem_de_um():
    ini = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
    s = marco_sessao_mente("s1", "UC1", "ciclo_diario", "concluida", None, 1, None, ini, None, None, None)
    assert s.detalhe["notas"] == ["1 ferramenta usada"]
    zero = marco_sessao_mente("s1", "UC1", "ciclo_diario", "concluida", None, 0, None, ini, None, None, None)
    assert zero.detalhe["notas"] == ["0 ferramentas usadas"]
    assert marco_licao("l1", "UC1", "s1", "R", "baixa", 1, Q).detalhe["notas"] == ["confiança baixa", "1 vídeo"]
    assert marco_desempenho_registrado("r1", "UC1", "v", "T", 7, 1, Q, "c1").detalhe["notas"] == ["1 view"]
    assert marco_desempenho_registrado("r1", "UC1", "v", "T", 7, 0, Q, "c1").detalhe["notas"] == ["0 views"]


def test_sessao_com_datas_inconsistentes_omite_a_duracao():
    ini = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
    antes = datetime(2026, 12, 4, 8, 0, tzinfo=UTC)
    ingenua = datetime(2026, 12, 4, 9, 5)
    for fim in (antes, None, ingenua):
        m = marco_sessao_mente("s1", "UC1", "ciclo_diario", "concluida", None, 2, None, ini, fim, None, None)
        assert m is not None and m.detalhe["notas"] == ["2 ferramentas usadas"]


def test_publicacao_com_data_ruim_ou_sem_fuso():
    sp = ZoneInfo("America/Sao_Paulo")
    ruim = marco_publicacao_concluida("r1", "UC1", "vid", "T", {}, "ontem à tarde", Q, sp)
    assert ruim.tipo == "publicacao.agendada" and ruim.titulo == "Vídeo longo agendado no YouTube"
    assert ruim.detalhe["publicar_em"] == "ontem à tarde"
    aware = marco_publicacao_concluida("r1", "UC1", "vid", "T", {}, datetime(2026, 12, 3, 23, 0, tzinfo=UTC), Q, sp)
    assert aware.titulo == "Vídeo longo agendado para 03/12 às 20:00"
    assert aware.detalhe["publicar_em"] == "2026-12-03T23:00:00.000000+00:00"
    ingenua = marco_publicacao_concluida("r1", "UC1", "vid", "T", {}, datetime(2026, 12, 3, 23, 0), Q, sp)
    assert ingenua.titulo == "Vídeo longo agendado para 03/12 às 20:00"
    texto = marco_publicacao_concluida("r1", "UC1", "vid", "T", {}, "2026-12-03T23:00:00", Q, sp)
    assert texto.titulo == "Vídeo longo agendado para 03/12 às 20:00"


def test_detalhe_serializa_em_json_puro():
    import json

    ini = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
    marcos = [
        marco_publicacao_concluida("r1", "UC1", "vid", "T", {}, datetime(2026, 12, 3, 23, 0, tzinfo=UTC), Q, ZoneInfo("UTC")),
        marco_agendamento_cancelado("e1", "r1", "UC1", "vid", "T", datetime(2026, 12, 10, 12, 0, tzinfo=UTC), Q, "c1"),
        marco_video_editado("c1", "r1", "UC1", "T", {}, {"palavras_legenda": 4, "beats": ["b1"]}, Q),
        marco_sessao_mente("s1", "UC1", "ciclo_diario", "concluida", None, 2, 0.5, ini, ini.replace(minute=5), None, None),
    ]
    for m in marcos:
        json.dumps(m.detalhe)
