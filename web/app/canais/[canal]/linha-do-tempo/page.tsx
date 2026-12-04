import { LinhaDoTempo } from "../../../../components/linha-do-tempo";

export default async function LinhaDoTempoPage({ params }: { params: Promise<{ canal: string }> }) {
  return <LinhaDoTempo canal={(await params).canal} />;
}
