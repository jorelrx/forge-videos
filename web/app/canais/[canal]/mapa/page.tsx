import { MapaConteudo } from "../../../../components/mapa-conteudo";

export default async function MapaPage({ params }: { params: Promise<{ canal: string }> }) {
  return <MapaConteudo canal={(await params).canal} />;
}
