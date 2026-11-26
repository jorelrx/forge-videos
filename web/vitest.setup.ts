import { afterEach } from "vitest";

// A tela corrente vive no hash da URL; o jsdom mantém a URL entre testes do
// mesmo arquivo, então cada teste começa de novo na Produção.
// O mesmo vale para preferências locais (painel de atividade aberto).
afterEach(() => {
  window.history.replaceState(null, "", "/");
  window.localStorage.clear();
});
