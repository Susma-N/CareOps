import { PublicBookingView } from "@/components/PublicBookingView";

export default async function BookSlugPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = await params;
  return <PublicBookingView slug={slug} />;
}
