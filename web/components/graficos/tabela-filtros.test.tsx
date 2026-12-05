import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { TabelaDados, type ColunaTabela } from "./tabela-dados";
import { FiltrosPainel } from "./filtros-painel";

interface L { id: string; nome: string; views: number | null }
const linhas: L[] = [{ id: "a", nome: "Padrão", views: 18 }, { id: "b", nome: "Comentários", views: null }, { id: "c", nome: "Gancho inicial", views: 1200 }];
const colunas: ColunaTabela<L>[] = [
  { id: "nome", titulo: "Fluxo", ordenavel: true, valor: (l) => l.nome },
  { id: "views", titulo: "Views D+7", numerica: true, ordenavel: true, valor: (l) => l.views },
];
const nomes = () => screen.getAllByRole("row").slice(1).map((r) => within(r).getAllByRole("cell")[0].textContent);

describe("TabelaDados", () => {
  it("mostra número em pt-BR, ausente como travessão e legenda acessível", () => {
    render(<TabelaDados colunas={colunas} linhas={linhas} chave={(l) => l.id} legenda="Resumo por fluxo"/>);
    expect(screen.getByRole("table", { name: "Resumo por fluxo" })).toBeTruthy();
    expect(screen.getByText("1.200").className).toContain("num");
    expect(screen.getByText("—")).toBeTruthy();
    expect(nomes()).toEqual(["Padrão", "Comentários", "Gancho inicial"]);
  });
  it("ordena numérica decrescente primeiro, inverte, e deixa nulo por último", async () => {
    render(<TabelaDados colunas={colunas} linhas={linhas} chave={(l) => l.id} legenda="t"/>);
    const botao = screen.getByRole("button", { name: "Views D+7" });
    await userEvent.click(botao);
    expect(nomes()).toEqual(["Gancho inicial", "Padrão", "Comentários"]);
    expect(botao.closest("th")?.getAttribute("aria-sort")).toBe("descending");
    await userEvent.click(botao);
    expect(nomes()).toEqual(["Padrão", "Gancho inicial", "Comentários"]);
    expect(botao.closest("th")?.getAttribute("aria-sort")).toBe("ascending");
    await userEvent.click(screen.getByRole("button", { name: "Fluxo" }));
    expect(nomes()).toEqual(["Comentários", "Gancho inicial", "Padrão"]);
  });
  it("alturaMaxima dá rolagem vertical ao invólucro; sem ela nada muda", () => {
    const { container, rerender } = render(<TabelaDados colunas={colunas} linhas={linhas} chave={(l) => l.id} legenda="t" alturaMaxima={240}/>);
    const invol = container.querySelector(".table-wrap") as HTMLElement;
    expect(invol.style.maxHeight).toBe("240px");
    expect(invol.style.overflowY).toBe("auto");
    expect(invol.hasAttribute("data-rolagem")).toBe(true);
    rerender(<TabelaDados colunas={colunas} linhas={linhas} chave={(l) => l.id} legenda="t"/>);
    const sem = container.querySelector(".table-wrap") as HTMLElement;
    expect(sem.style.maxHeight).toBe("");
    expect(sem.style.overflowY).toBe("");
    expect(sem.hasAttribute("data-rolagem")).toBe(false);
  });
  it("com aoOrdenar não reordena, só avisa", async () => {
    const aoOrdenar = vi.fn();
    render(<TabelaDados colunas={colunas} linhas={linhas} chave={(l) => l.id} legenda="t" aoOrdenar={aoOrdenar}/>);
    await userEvent.click(screen.getByRole("button", { name: "Views D+7" }));
    expect(aoOrdenar).toHaveBeenCalledWith("views", "desc");
    expect(nomes()).toEqual(["Padrão", "Comentários", "Gancho inicial"]);
  });
  it("linha clicável é alcançável por um botão e Enter nele abre", async () => {
    const aoClicar = vi.fn();
    const { rerender } = render(<TabelaDados colunas={colunas} linhas={linhas} chave={(l) => l.id} legenda="t" aoClicarLinha={aoClicar}/>);
    for (const tr of screen.getAllByRole("row")) expect(tr.hasAttribute("tabindex")).toBe(false);
    await userEvent.click(screen.getByText("Padrão"));
    expect(aoClicar).toHaveBeenCalledTimes(1);
    expect(aoClicar).toHaveBeenCalledWith(linhas[0]);
    // clique em outra célula da linha continua valendo
    await userEvent.click(screen.getByText("1.200"));
    expect(aoClicar).toHaveBeenLastCalledWith(linhas[2]);
    const botao = screen.getByRole("button", { name: "Gancho inicial" });
    expect(botao.closest("td")).toBe(screen.getAllByRole("row")[3].querySelector("td"));
    botao.focus();
    await userEvent.keyboard("{Enter}");
    expect(aoClicar).toHaveBeenCalledTimes(3);
    expect(aoClicar).toHaveBeenLastCalledWith(linhas[2]);
    rerender(<TabelaDados colunas={colunas} linhas={[]} chave={(l) => l.id} legenda="t" vazio="Nenhum fluxo no período."/>);
    expect(screen.getByText("Nenhum fluxo no período.")).toBeTruthy();
  });
  it("célula com link própria não ganha botão em volta", async () => {
    const aoClicar = vi.fn();
    const comLink: ColunaTabela<L>[] = [
      { id: "nome", titulo: "Vídeo", valor: (l) => l.nome, celula: (l) => <a href={`/v/${l.id}`}>{l.nome}</a> },
      colunas[1],
    ];
    render(<TabelaDados colunas={comLink} linhas={linhas} chave={(l) => l.id} legenda="t" aoClicarLinha={aoClicar}/>);
    const linha = screen.getAllByRole("row")[1];
    expect(linha.querySelectorAll("a, button, [tabindex]")).toHaveLength(1);
    expect(within(linha).getByRole("link", { name: "Padrão" })).toBeTruthy();
    await userEvent.click(screen.getByText("1.200"));
    expect(aoClicar).toHaveBeenCalledWith(linhas[2]);
  });
  it("ordem controlada não reordena localmente e mostra a seta da prop", async () => {
    const aoOrdenar = vi.fn();
    const { rerender } = render(<TabelaDados colunas={colunas} linhas={linhas} chave={(l) => l.id} legenda="t"
      ordem={{ coluna: "views", sentido: "desc" }} aoOrdenar={aoOrdenar}/>);
    const th = (nome: string) => screen.getByRole("button", { name: nome }).closest("th")!;
    expect(th("Views D+7").getAttribute("aria-sort")).toBe("descending");
    expect(th("Views D+7").textContent).toContain("▼");
    expect(th("Fluxo").getAttribute("aria-sort")).toBe("none");
    expect(nomes()).toEqual(["Padrão", "Comentários", "Gancho inicial"]);
    // clique só avisa: a seta e as linhas seguem a prop
    await userEvent.click(screen.getByRole("button", { name: "Views D+7" }));
    expect(aoOrdenar).toHaveBeenCalledWith("views", "asc");
    expect(th("Views D+7").getAttribute("aria-sort")).toBe("descending");
    expect(nomes()).toEqual(["Padrão", "Comentários", "Gancho inicial"]);
    await userEvent.click(screen.getByRole("button", { name: "Fluxo" }));
    expect(aoOrdenar).toHaveBeenLastCalledWith("nome", "asc");
    rerender(<TabelaDados colunas={colunas} linhas={linhas} chave={(l) => l.id} legenda="t"
      ordem={{ coluna: "nome", sentido: "asc" }} aoOrdenar={aoOrdenar}/>);
    expect(th("Fluxo").getAttribute("aria-sort")).toBe("ascending");
    expect(th("Fluxo").textContent).toContain("▲");
    expect(th("Views D+7").getAttribute("aria-sort")).toBe("none");
    expect(nomes()).toEqual(["Padrão", "Comentários", "Gancho inicial"]);
  });
});

describe("FiltrosPainel", () => {
  const filtros = [
    { id: "formato", rotulo: "Formato", tipo: "segmentado" as const, valor: "longo", opcoes: [{ valor: "longo", rotulo: "Longo" }, { valor: "short", rotulo: "Short" }] },
    { id: "periodo", rotulo: "Período", tipo: "selecao" as const, valor: "tudo", opcoes: [{ valor: "tudo", rotulo: "Desde o início" }, { valor: "30", rotulo: "Últimos 30 dias" }] },
  ];
  it("segmentado marca o ativo e avisa a troca", async () => {
    const aoMudar = vi.fn();
    render(<FiltrosPainel filtros={filtros} aoMudar={aoMudar}/>);
    const grupo = screen.getByRole("group", { name: "Formato" });
    expect(within(grupo).getByRole("button", { name: "Longo" }).getAttribute("aria-pressed")).toBe("true");
    await userEvent.click(within(grupo).getByRole("button", { name: "Short" }));
    expect(aoMudar).toHaveBeenCalledWith("formato", "short");
  });
  it("opção com cor desenha a bolinha antes do rótulo; sem cor, não", () => {
    const comCor = [{ id: "cat", rotulo: "Categoria", tipo: "segmentado" as const, valor: "a",
      opcoes: [{ valor: "a", rotulo: "Produção", cor: "var(--cat-producao)" }, { valor: "b", rotulo: "Todas" }] }];
    const { container } = render(<FiltrosPainel filtros={comCor} aoMudar={() => {}}/>);
    const pontos = container.querySelectorAll(".filtro-ponto");
    expect(pontos).toHaveLength(1);
    expect((pontos[0] as HTMLElement).style.background).toContain("--cat-producao");
    expect(pontos[0].getAttribute("aria-hidden")).toBe("true");
    expect(screen.getByRole("button", { name: "Produção" }).firstElementChild).toBe(pontos[0]);
    expect(screen.getByRole("button", { name: "Todas" }).querySelector(".filtro-ponto")).toBeNull();
  });
  it("seleção com rótulo avisa a troca", async () => {
    const aoMudar = vi.fn();
    render(<FiltrosPainel filtros={filtros} aoMudar={aoMudar}/>);
    await userEvent.selectOptions(screen.getByLabelText("Período"), "30");
    expect(aoMudar).toHaveBeenCalledWith("periodo", "30");
  });
});
