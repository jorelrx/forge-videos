import { useCallback, useEffect, useRef, useState } from "react";
import { artifactContentUrl, createStudioApi, getShorts, listRunArtifacts, type StudioApi } from "../lib/api";
import type { Artifact, PropostaShortView, RunSummary, RunView } from "../lib/contracts";
import { resumirArtefatos, type MidiaRun, type VideoPublicado } from "../lib/midia-mapa";
import { carregarCatalogoCanal } from "./use-catalogo-canal";

/** Uma passagem do acervo como a pesquisa da execução guardou (`video/research.json`). */
export interface PassagemAcervo {
  path: string;
  title: string;
  authors: string[];
  text: string;
  url: string;
}

export interface SecaoRoteiro {
  nome: string;
  conteudo: string;
}

export interface DetalheRun {
  run: RunView;
  passagens: Map<string, PassagemAcervo>;
  secoes: SecaoRoteiro[];
}

export interface FontesMapa {
  carregarRuns: () => Promise<RunSummary[]>;
  carregarPropostas: (runId: string) => Promise<PropostaShortView[]>;
  carregarRun: (runId: string) => Promise<RunView>;
  carregarJson: (artifactId: string) => Promise<unknown>;
  /** Artefatos de uma execução: capa, cenas e vídeo dos cartões. */
  carregarArtefatos?: (runId: string) => Promise<Artifact[]>;
  /** Vídeos publicados do canal, com o `run_id` que os liga ao Forge. */
  carregarCatalogo?: (canal: string) => Promise<VideoPublicado[]>;
  urlArtefato?: (artifactId: string) => string;
}

const PAGINA = 100;
const SIMULTANEAS = 4;

export function fontesPadrao(api: StudioApi = createStudioApi()): FontesMapa {
  return {
    async carregarRuns() {
      const todas: RunSummary[] = [];
      for (let offset = 0; ; offset += PAGINA) {
        const pagina = await api.getRuns(PAGINA, offset);
        todas.push(...pagina.items);
        if (pagina.items.length < PAGINA || todas.length >= pagina.total) return todas;
      }
    },
    async carregarPropostas(runId) {
      const view = await getShorts(runId);
      return view.lotes.filter((lote) => !lote.desatualizado).flatMap((lote) => lote.propostas);
    },
    carregarRun: (runId) => api.getRun(runId),
    carregarArtefatos: (runId) => listRunArtifacts(runId),
    carregarCatalogo: carregarCatalogoCanal,
    urlArtefato: (id) => artifactContentUrl(id),
    async carregarJson(artifactId) {
      const resposta = await fetch(artifactContentUrl(artifactId), { credentials: "same-origin" });
      if (!resposta.ok) throw new Error("Arquivo indisponível");
      return resposta.json();
    },
  };
}

function passagens(json: unknown): Map<string, PassagemAcervo> {
  const lista = (json as { passages?: unknown })?.passages;
  const mapa = new Map<string, PassagemAcervo>();
  if (!Array.isArray(lista)) return mapa;
  for (const item of lista) {
    if (!item || typeof item.path !== "string") continue;
    mapa.set(item.path, {
      path: item.path,
      title: String(item.title ?? ""),
      authors: Array.isArray(item.authors) ? item.authors.map(String) : [],
      text: String(item.text ?? ""),
      url: String(item.url ?? ""),
    });
  }
  return mapa;
}

function secoes(json: unknown): SecaoRoteiro[] {
  const lista = (json as { secoes?: unknown })?.secoes;
  if (!Array.isArray(lista)) return [];
  return lista
    .filter((s) => s && typeof s.nome === "string")
    .map((s) => ({ nome: String(s.nome), conteudo: String(s.conteudo ?? "") }));
}

/** Executa `tarefas` com no máximo `limite` em paralelo; falha de uma não derruba as outras. */
async function emLotes<T>(itens: T[], limite: number, tarefa: (item: T) => Promise<void>) {
  let proximo = 0;
  async function trabalhador() {
    while (proximo < itens.length) {
      const item = itens[proximo++];
      try { await tarefa(item); } catch { /* Ramo sem propostas: o mapa segue sem ele. */ }
    }
  }
  await Promise.all(Array.from({ length: Math.min(limite, itens.length) }, trabalhador));
}

export function useMapaConteudo(fontes: FontesMapa, canal = "") {
  const [runs, setRuns] = useState<RunSummary[] | null>(null);
  const [propostas, setPropostas] = useState<Record<string, PropostaShortView[]>>({});
  const [midia, setMidia] = useState<Record<string, MidiaRun>>({});
  const [publicados, setPublicados] = useState<Record<string, VideoPublicado>>({});
  const [erro, setErro] = useState("");
  const [versao, setVersao] = useState(0);
  const detalhes = useRef(new Map<string, Promise<DetalheRun>>());

  useEffect(() => {
    let ativo = true;
    setErro("");
    (async () => {
      try {
        const lista = await fontes.carregarRuns();
        if (!ativo) return;
        setRuns(lista);
        // Catálogo e arquivos chegam aos poucos; o mapa já aparece sem eles.
        if (fontes.carregarCatalogo && canal) {
          fontes.carregarCatalogo(canal).then((videos) => {
            if (!ativo) return;
            const porRun: Record<string, VideoPublicado> = {};
            for (const video of videos) if (video.run_id && !porRun[video.run_id]) porRun[video.run_id] = video;
            setPublicados(porRun);
          }).catch(() => { /* Sem catálogo: cartões sem números do YouTube. */ });
        }
        const carregarArtefatos = fontes.carregarArtefatos;
        const url = fontes.urlArtefato ?? artifactContentUrl;
        if (carregarArtefatos) {
          void emLotes(lista, SIMULTANEAS, async (item) => {
            const artefatos = await carregarArtefatos(item.run.id);
            if (ativo) setMidia((atual) => ({ ...atual, [item.run.id]: resumirArtefatos(artefatos, url) }));
          });
        }
        // Propostas só existem para longos concluídos.
        const longos = lista.filter((r) => r.run.status === "completed" && r.run.config_snapshot?.formato !== "short");
        await emLotes(longos, SIMULTANEAS, async (longo) => {
          const lista = await fontes.carregarPropostas(longo.run.id);
          if (ativo && lista.length) setPropostas((atual) => ({ ...atual, [longo.run.id]: lista }));
        });
      } catch {
        if (ativo) setErro("Não foi possível carregar o catálogo de execuções.");
      }
    })();
    return () => { ativo = false; };
  }, [fontes, canal, versao]);

  const recarregar = useCallback(() => {
    detalhes.current.clear();
    setVersao((v) => v + 1);
  }, []);

  /** Arquivos da execução (pesquisa e roteiro), uma busca por execução por visita. */
  const detalhe = useCallback((runId: string): Promise<DetalheRun> => {
    const emCache = detalhes.current.get(runId);
    if (emCache) return emCache;
    const promessa = (async () => {
      const run = await fontes.carregarRun(runId);
      const atual = (kind: string) => run.artifacts?.filter((a) => a.kind === kind && a.is_current !== false).at(-1);
      const pesquisa = atual("research_bundle");
      const roteiro = atual("roteiro");
      const [jsonPesquisa, jsonRoteiro] = await Promise.all([
        pesquisa ? fontes.carregarJson(pesquisa.id).catch(() => null) : null,
        roteiro ? fontes.carregarJson(roteiro.id).catch(() => null) : null,
      ]);
      return { run, passagens: passagens(jsonPesquisa), secoes: secoes(jsonRoteiro) };
    })();
    promessa.catch(() => detalhes.current.delete(runId));
    detalhes.current.set(runId, promessa);
    return promessa;
  }, [fontes]);

  return { runs, propostas, midia, publicados, erro, recarregar, detalhe };
}
