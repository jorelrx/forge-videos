"use client";

import React, { useEffect, useState } from "react";
import { formatarDataHora, mensagemDeErro } from "../lib/mente";
import { fontesEstudos, formatarNumero, type DemandaResposta, type TermoDemanda } from "../lib/mente-estudos";

/** A busca plana do YouTube não traz data: sem nenhuma, "0 dos últimos 90 dias" mentiria. */
function recencia(c: TermoDemanda["concorrencia"]): string {
  if (c.total > 0 && c.sem_data === c.total) return "sem data";
  return `${c.recentes_90d} dos últimos 90 dias`;
}

/** Termos já pesquisados pela Mente (lidos do banco; nunca consulta a rede). */
export function MenteDemanda({ canal }: { canal: string }) {
  const [dados, setDados] = useState<DemandaResposta | null>(null);
  const [erro, setErro] = useState("");

  useEffect(() => {
    let vivo = true;
    fontesEstudos.demanda(canal).then(
      (d) => { if (vivo) setDados(d); },
      (e) => { if (vivo) setErro(mensagemDeErro(e, "Não foi possível carregar a demanda.")); },
    );
    return () => { vivo = false; };
  }, [canal]);

  if (erro) return <div className="insight-alert mente-alerta" role="alert">{erro}</div>;
  if (!dados) return <p className="empty-state" role="status">Carregando…</p>;
  return <section className="panel mente-demanda" aria-label="Demanda por termo">
    <p><small>{dados.rotulo}</small></p>
    {dados.termos.length === 0 ? <p className="empty-state">A Mente ainda não pesquisou nenhum termo.</p>
      : <ul>{dados.termos.map((t) => <li key={`${t.termo}-${t.idioma}-${t.regiao}`}>
        <h4>{t.termo}</h4>
        <small><time dateTime={t.coletado_em}>{formatarDataHora(t.coletado_em)}</time> · {t.idioma}/{t.regiao}</small>
        <dl className="mente-fatos">
          <div><dt>Sugestões</dt><dd>{t.sugestoes.length ? t.sugestoes.join("; ") : "—"}</dd></div>
          <div><dt>Interrogativas</dt><dd>{t.demanda.interrogativas.length ? t.demanda.interrogativas.join("; ") : "—"}</dd></div>
          <div><dt>Modificadores</dt><dd>{t.demanda.modificadores.length ? t.demanda.modificadores.join(", ") : "—"}</dd></div>
          <div><dt>Concorrência</dt><dd>
            {t.concorrencia.total} vídeos, {recencia(t.concorrencia)}, {t.concorrencia.canais_distintos_top10} canais no top 10;
            mediana de views {formatarNumero(t.concorrencia.mediana_views === null ? null : Math.round(t.concorrencia.mediana_views))}
          </dd></div>
          <div><dt>Palavras-chave</dt><dd>{t.palavras_chave.length ? t.palavras_chave.join(", ") : "—"}</dd></div>
        </dl>
      </li>)}</ul>}
  </section>;
}
