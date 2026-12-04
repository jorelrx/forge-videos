"use client";

export interface OpcaoFiltro { valor: string; rotulo: string; cor?: string }
export interface Filtro { id: string; rotulo: string; tipo: "segmentado" | "selecao"; opcoes: OpcaoFiltro[]; valor: string }

export function FiltrosPainel({ filtros, aoMudar }: { filtros: Filtro[]; aoMudar: (id: string, valor: string) => void }) {
  return (
    <div className="filtros-painel" role="group" aria-label="Filtros">
      {filtros.map((f) => f.tipo === "segmentado" ? (
        <div key={f.id} className="filtro-painel" role="group" aria-label={f.rotulo}>
          <span className="filtro-rotulo" aria-hidden="true">{f.rotulo}</span>
          <div className="segmented">
            {f.opcoes.map((o) => (
              <button key={o.valor} type="button" aria-pressed={o.valor === f.valor} onClick={() => aoMudar(f.id, o.valor)}>
                {o.cor ? <span className="filtro-ponto" style={{ background: o.cor }} aria-hidden="true" /> : null}
                {o.rotulo}
              </button>
            ))}
          </div>
        </div>
      ) : (
        <label key={f.id} className="filtro-painel">
          <span className="filtro-rotulo">{f.rotulo}</span>
          <select value={f.valor} onChange={(e) => aoMudar(f.id, e.target.value)}>
            {f.opcoes.map((o) => <option key={o.valor} value={o.valor}>{o.rotulo}</option>)}
          </select>
        </label>
      ))}
    </div>
  );
}
