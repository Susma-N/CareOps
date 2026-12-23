import { PublicContactView } from "@/components/PublicContactView";

export default async function ContactSlugPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = await params;
  return <PublicContactView slug={slug} />;
}
