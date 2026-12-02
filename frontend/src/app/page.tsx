import { Pipeline } from "@/components/Pipeline";
import { Uploader } from "@/components/Uploader";
import { gradientText } from "@/lib/ui";

export default async function UploadPage({
  searchParams,
}: {
  searchParams: Promise<{ batch?: string }>;
}) {
  const { batch } = await searchParams;
  const batches = (batch ?? "").split(",").filter((id) => /^[0-9a-f-]{36}$/.test(id));
  return (
    <div className="mx-auto max-w-4xl space-y-8">
      <div className="space-y-3 text-center">
        <h1 className="text-4xl font-extrabold tracking-tight sm:text-5xl">
          Upload documents, <span className={gradientText}>get clean data</span>
        </h1>
        <p className="mx-auto max-w-2xl text-neutral-600">
          PDF, JPG, PNG, TIFF, XLSX, XLS and CSV, up to 50 MB each. A PDF may hold many
          invoices.
        </p>
      </div>
      <Pipeline />
      <Uploader initialBatches={batches} />
    </div>
  );
}
