"use client";

import React, { useEffect, useState } from "react";
import { mensagemDeErro, type Agente, type EstadoMente, type FontesMente } from "../lib/mente";
import { linhaDoAgente, ROTULO_AGENTE } from "../lib/mente-agentes";

/** Bloco "Agentes" de Hoje: uma linha por agente, com a rodada de hoje, "Rodar agora" e o interruptor. */
export function MenteAgentes({ canal, estado, fontes, onAbrirSessao, onMudou }: {
  canal: string;
  estado: EstadoMente;
  fontes: FontesMente;
  onAbrirSessao: (id: string) => void;
  onMudou: () => void;
}) {
  const itens = estado.agentes ?? [];
  const [ocupado, setOcupado] = useState<Agente | null>(null);
  const [erro, setErro] = useState("");
  /** Interruptor acionado e ainda não confirmado pela releitura do estado. */
  const [ligados, setLigados] = useState<Partial<Record<Agente, boolean>>>({});
  // O estado relido é a palavra final: o valor local só vale até ele chegar.
  useEffect(() => setLigados({}), [estado]);

  if (itens.length === 0) return null;

  async function agir(agente: Agente, tarefa: () => Promise<void>, padrao: string) {
    setOcupado(agente);
    setErro("");
    try {
      await tarefa();
    } catch (e) {
      setErro(mensagemDeErro(e, padrao));
    } finally {
      setOcupado(null);
      onMudou();
    }
  }

  const agora = new Date();
  const parada = !estado.ativa || estado.pausada;
  return <section className="panel mente-agentes" aria-label="Agentes">
    <h2>Agentes</h2>
    {erro && <p className="mente-falha" role="alert">{erro}</p>}
    <ul className="mente-agentes-lista">
      {itens.map((item) => {
        const rotulo = ROTULO_AGENTE[item.agente];
        const ligado = ligados[item.agente] ?? item.ligado;
        const linha = linhaDoAgente({ ...item, ligado }, agora);
        const rodada = item.rodada;
        return <li key={item.agente} className="mente-agente" aria-label={rotulo}>
          <strong className="mente-agente-nome">{rotulo}</strong>
          {rodada ? <button type="button" className="mente-link mente-agente-rodada"
            aria-label={`Ver rodada de ${rotulo}: ${linha.situacao}`} onClick={() => onAbrirSessao(rodada.sessao_id)}>
            <span>{linha.situacao}</span>{linha.detalhe && <span className="mente-agente-detalhe">{linha.detalhe}</span>}
          </button> : <span className="mente-agente-rodada"><span>{linha.situacao}</span></span>}
          {linha.podeRodar
            ? <button type="button" className="btn btn-sm" disabled={ocupado !== null || parada}
              onClick={() => void agir(item.agente, async () => { await fontes.rodarAgente(canal, item.agente); },
                "Não foi possível pôr o agente na fila.")}>Rodar agora</button>
            : <span className="mente-agente-sem" aria-hidden="true">—</span>}
          <button type="button" role="switch" aria-checked={ligado} aria-label={`Agendar ${rotulo}`}
            className="mente-chave" disabled={ocupado !== null}
            onClick={() => void agir(item.agente, async () => {
              const novo = !ligado;
              const salvo = await fontes.ligarAgente(canal, item.agente, novo);
              setLigados((atual) => ({ ...atual, [item.agente]: salvo.ligado }));
            }, "Não foi possível mudar o agendamento do agente.")}>
            <span className="mente-chave-ponto" aria-hidden="true"/>
          </button>
        </li>;
      })}
    </ul>
  </section>;
}
