import { PublicFormView } from "@/components/PublicFormView";

export default async function PublicFormPage({
  params,
}: {
  params: Promise<{ slug: string; formId: string }>;
}) {
  const { slug, formId } = await params;
  return <PublicFormView slug={slug} formId={formId} />;
}
