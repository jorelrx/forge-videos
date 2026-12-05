export function escalaLinear(dominio: [number, number], faixa: [number, number]): (v: number) => number {
  const [d0, d1] = dominio;
  const [a0, a1] = faixa;
  return (v: number) => {
    if (d1 === d0) return a0;
    const x = Number.isFinite(v) && v >= Math.min(0, d0, d1) ? v : d0;
    return a0 + ((x - d0) / (d1 - d0)) * (a1 - a0);
  };
}

const PASSOS_BASE = [1, 2, 2.5, 5];

export function marcasDeEixo(max: number, alvo = 5): number[] {
  if (!Number.isFinite(max) || max <= 0) return [0, 1];
  const base = Math.floor(Math.log10(max / alvo));
  const passos: number[] = [];
  for (let e = base - 1; e <= base + 1; e++) {
    for (const m of PASSOS_BASE) passos.push(m * 10 ** e);
  }
  passos.sort((a, b) => a - b);
  const passo = passos.find((p) => Math.ceil(max / p - 1e-9) <= alvo) ?? passos[passos.length - 1];
  const n = Math.ceil(max / passo - 1e-9);
  return Array.from({ length: n + 1 }, (_, i) => Number((i * passo).toPrecision(12)));
}

export function mediana(valores: number[]): number | null {
  if (valores.length === 0) return null;
  const ordenados = [...valores].sort((a, b) => a - b);
  const meio = Math.floor(ordenados.length / 2);
  return ordenados.length % 2 === 1 ? ordenados[meio] : (ordenados[meio - 1] + ordenados[meio]) / 2;
}

export interface GrupoEmpilhado<T> { valor: number; itens: T[]; agrupado: boolean }

export function empilharPontos<T extends { valor: number }>(pontos: T[], limite = 5): GrupoEmpilhado<T>[] {
  const grupos = new Map<number, T[]>();
  for (const p of pontos) {
    const lista = grupos.get(p.valor);
    if (lista) lista.push(p);
    else grupos.set(p.valor, [p]);
  }
  return [...grupos.entries()]
    .sort(([a], [b]) => a - b)
    .map(([valor, itens]) => ({ valor, itens, agrupado: itens.length > limite }));
}

const formatador = (casas: number) => new Intl.NumberFormat("pt-BR", { maximumFractionDigits: casas });

export function numeroCompacto(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—";
  if (v < 0) {
    const modulo = numeroCompacto(-v);
    return modulo === "0" ? modulo : `-${modulo}`;
  }
  const x = v === 0 ? 0 : v;
  // Decide a unidade pelo valor já arredondado a 1 casa: 999.950 vira "1 mi", não "1.000 mil".
  const arredondado = (n: number) => Math.round(n * 10) / 10;
  if (arredondado(x) < 10_000) return formatador(1).format(x);
  if (arredondado(x / 1_000) < 1_000) return `${formatador(1).format(x / 1_000)} mil`;
  return `${formatador(1).format(x / 1_000_000)} mi`;
}

export function duracaoCurta(minutos: number | null | undefined): string {
  if (minutos == null || !Number.isFinite(minutos)) return "—";
  const total = Math.round(Math.max(0, minutos));
  if (total < 1) return "menos de 1 min";
  if (total < 60) return `${total} min`;
  const h = Math.floor(total / 60);
  const mm = String(total % 60).padStart(2, "0");
  return `${h} h ${mm}`;
}

export function tempoDeVideo(segundos: number): string {
  const s = Number.isFinite(segundos) ? Math.max(0, Math.floor(segundos)) : 0;
  const m = Math.floor(s / 60);
  return `${m}:${String(s % 60).padStart(2, "0")}`;
}

export function percentual(proporcao: number | null | undefined, casas = 0): string {
  if (proporcao == null || !Number.isFinite(proporcao)) return "—";
  const pct = Math.max(0, proporcao) * 100;
  const f = new Intl.NumberFormat("pt-BR", { minimumFractionDigits: casas, maximumFractionDigits: casas });
  return `${f.format(pct)}%`;
}

export function cortarTexto(texto: string, max: number): string {
  if (texto.length <= max) return texto;
  return `${texto.slice(0, max - 1).replace(/\s+$/, "")}…`;
}
