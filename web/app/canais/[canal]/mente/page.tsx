import { Mente } from "../../../../components/mente";

export default async function MentePage({ params }: { params: Promise<{ canal: string }> }) {
  return <Mente canal={(await params).canal} />;
}
