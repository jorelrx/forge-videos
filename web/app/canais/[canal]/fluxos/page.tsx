import { Fluxos } from "../../../../components/fluxos";

export default async function FluxosPage({ params }: { params: Promise<{ canal: string }> }) {
  return <Fluxos canal={(await params).canal} />;
}
