"use client";

import React, { useEffect, useState } from "react";
import { ApiError } from "../lib/api";
import { formatarDataHora } from "../lib/mente";
import {
  fontesModelos,
  type CorpoModelo,
  type EscopoMente,
  type EscopoModelo,
  type EscopoProducao,
  type FontesModelos,
  type ModelosConfiguracao,
  type OpcoesEscopo,
} from "../lib/modelos";

function mensagemFalha(erro: unknown): string {
  if (erro instanceof ApiError) {
    const { status, message } = erro.failure;
    if (/^Falha HTTP \d+$/.test(message)) return `Não foi possível salvar (HTTP ${status}). Tente de novo.`;
    return `${message} (HTTP ${status})`;
  }
  return "Não foi possível concluir. Tente de novo.";
}

function FormularioModelo({ escopo, titulo, atual, opcoes, fontes, aoMudar, okInicial, mente }: {
  escopo: EscopoModelo;
  titulo: string;
  atual: EscopoProducao | EscopoMente;
  opcoes: OpcoesEscopo;
  fontes: FontesModelos;
  aoMudar: (mensagem: string) => void;
  okInicial: string;
  mente?: EscopoMente;
}) {
  const [provider, setProvider] = useState(atual.provider);
  const [modelo, setModelo] = useState(atual.modelo ?? "");
  const [entrada, setEntrada] = useState(mente?.preco_entrada_usd_mtok != null ? String(mente.preco_entrada_usd_mtok) : "");
  const [saida, setSaida] = useState(mente?.preco_saida_usd_mtok != null ? String(mente.preco_saida_usd_mtok) : "");
  const [ocupado, setOcupado] = useState(false);
  const [erro, setErro] = useState("");
  const [ok, setOk] = useState(okInicial);

  const sugestoes = opcoes.sugestoes[provider] ?? [];
  const digitado = modelo.trim();
  const pedePreco = escopo === "mente" && digitado !== "" && !sugestoes.includes(digitado);
  const semChave = opcoes.chave_presente[provider] === false;
  const listaId = `modelos-${escopo}-sugestoes`;

  async function salvar(evento: React.FormEvent) {
    evento.preventDefault();
    setErro("");
    setOk("");
    const corpo: CorpoModelo = { provider, modelo: digitado === "" ? null : digitado };
    if (pedePreco) {
      corpo.preco_entrada_usd_mtok = Number(entrada);
      corpo.preco_saida_usd_mtok = Number(saida);
    }
    setOcupado(true);
    try {
      await fontes.salvar(escopo, corpo);
      aoMudar("Modelo salvo.");
    } catch (e) {
      setErro(mensagemFalha(e));
    } finally {
      setOcupado(false);
    }
  }

  async function restaurar() {
    setErro("");
    setOk("");
    setOcupado(true);
    try {
      await fontes.restaurar(escopo);
      aoMudar("Modelo salvo.");
    } catch (e) {
      setErro(mensagemFalha(e));
    } finally {
      setOcupado(false);
    }
  }

  return (
    <section className="panel" aria-label={titulo}>
      <h3>{titulo}</h3>
      <form className="video-form" onSubmit={(e) => void salvar(e)}>
        <div className="field">
          <label htmlFor={`modelos-${escopo}-provider`}>Provider</label>
          <select id={`modelos-${escopo}-provider`} value={provider} onChange={(e) => setProvider(e.target.value)}>
            {opcoes.providers.map((p) => <option key={p} value={p}>{p}</option>)}
          </select>
          {semChave && (
            <small className="field-hint">Defina FORGE_{provider.toUpperCase().replace(/-/g, "_")}_API_KEY no .env.</small>
          )}
        </div>
        <div className="field">
          <label htmlFor={`modelos-${escopo}-modelo`}>Modelo</label>
          <input
            id={`modelos-${escopo}-modelo`}
            type="text"
            list={listaId}
            autoComplete="off"
            maxLength={200}
            value={modelo}
            aria-describedby={`modelos-${escopo}-dica`}
            onChange={(e) => setModelo(e.target.value)}
          />
          <datalist id={listaId}>
            {sugestoes.map((s) => <option key={s} value={s} />)}
          </datalist>
          <small id={`modelos-${escopo}-dica`} className="field-hint">Vazio usa o modelo padrão do provider.</small>
        </div>
        {pedePreco && (
          <div className="form-row">
            <div className="field">
              <label htmlFor={`modelos-${escopo}-entrada`}>Preço de entrada (US$ por milhão de tokens)</label>
              <input id={`modelos-${escopo}-entrada`} type="number" step="any" min="0" required value={entrada}
                onChange={(e) => setEntrada(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor={`modelos-${escopo}-saida`}>Preço de saída (US$ por milhão de tokens)</label>
              <input id={`modelos-${escopo}-saida`} type="number" step="any" min="0" required value={saida}
                onChange={(e) => setSaida(e.target.value)} />
            </div>
          </div>
        )}
        <p className="field-hint">
          {atual.origem === "tela"
            ? `Alterado por ${atual.atualizado_por_nome ?? "conta desconhecida"} em ${formatarDataHora(atual.atualizado_em)}`
            : "Do .env"}
        </p>
        <p className="field-hint">Vale a partir da próxima etapa ou sessão. O que está rodando termina com o modelo atual.</p>
        {escopo === "mente" && (
          <p className="field-hint">Conversas já abertas seguem com o modelo em que começaram.</p>
        )}
        <div className="form-row">
          <button className="btn btn-primary btn-sm" type="submit" disabled={ocupado}>Salvar</button>
          {atual.origem === "tela" && (
            <button className="btn btn-sm" type="button" disabled={ocupado} onClick={() => void restaurar()}>Voltar ao .env</button>
          )}
        </div>
        {ok && <small className="field-hint" role="status">{ok}</small>}
        {erro && <small className="flow-form-error" role="alert">{erro}</small>}
      </form>
    </section>
  );
}

export function ModelosConfig({ fontes = fontesModelos }: { fontes?: FontesModelos }) {
  const [dados, setDados] = useState<ModelosConfiguracao | null>(null);
  const [erro, setErro] = useState("");
  const [versao, setVersao] = useState(0);
  const [msgs, setMsgs] = useState<Record<string, string>>({});

  useEffect(() => {
    let vivo = true;
    fontes.ler().then(
      (d) => { if (vivo) { setDados(d); setErro(""); } },
      (e) => { if (vivo) setErro(mensagemFalha(e)); },
    );
    return () => { vivo = false; };
  }, [fontes, versao]);

  if (erro && !dados) return <div className="panel"><small className="flow-form-error">{erro}</small></div>;
  if (!dados) return <div className="panel" aria-busy="true">Carregando modelos...</div>;
  const recarregar = (escopo: string) => (mensagem: string) => {
    setMsgs((m) => ({ ...m, [escopo]: mensagem }));
    setVersao((v) => v + 1);
  };
  return (
    <>
      <FormularioModelo
        key={`producao-${versao}`}
        escopo="producao"
        titulo="Produção (pesquisa, roteiro, revisão, embalagem)"
        atual={dados.producao}
        opcoes={dados.opcoes.producao}
        fontes={fontes}
        aoMudar={recarregar("producao")}
        okInicial={msgs.producao ?? ""}
      />
      <FormularioModelo
        key={`mente-${versao}`}
        escopo="mente"
        titulo="Mente do canal"
        atual={dados.mente}
        opcoes={dados.opcoes.mente}
        fontes={fontes}
        aoMudar={recarregar("mente")}
        okInicial={msgs.mente ?? ""}
        mente={dados.mente}
      />
    </>
  );
}
