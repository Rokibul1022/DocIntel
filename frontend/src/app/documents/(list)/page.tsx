import Link from "next/link";

import { AutoRefresh } from "@/components/AutoRefresh";
import { DocumentTable } from "@/components/DocumentTable";
import { EmptyState } from "@/components/EmptyState";
import { Pager } from "@/components/Pager";
import { StatusOverview, type Counts } from "@/components/StatusOverview";
import { tryApi } from "@/lib/api";
import { isFinished, positiveInt, queryString, statusLabel } from "@/lib/format";
import type { DocumentList } from "@/lib/types";
import { button, card, input, label, link, muted, title } from "@/lib/ui";

const SIZE = 25;
const STATUSES = ["queued", "ingesting", "extracting", "validating", "indexing", "done", "needs_review", "failed"];

type Params = Partial<
  Record<"status" | "supplier" | "invoice_number" | "from" | "to" | "page", string>
>;

/** Totals over all documents, whatever the filters below show. */
async function countDocuments(): Promise<Counts | null> {
  const [total, done, needsReview, failed] = await Promise.all(
    ["", "&status=done", "&status=needs_review", "&status=failed"].map((filter) =>
      tryApi<DocumentList>(`/documents?size=1${filter}`),
    ),
  );
  if (!total.data || !done.data || !needsReview.data || !failed.data) return null;
  return {
    total: total.data.total,
    done: done.data.total,
    needsReview: needsReview.data.total,
    failed: failed.data.total,
  };
}

export default async function DocumentsPage({
  searchParams,
}: {
  searchParams: Promise<Params>;
}) {
  const params = await searchParams;
  const page = positiveInt(params.page, 1);
  const filters = {
    status: params.status,
    supplier: params.supplier,
    invoice_number: params.invoice_number,
    from: params.from,
    to: params.to,
  };
  const [{ data, error }, counts] = await Promise.all([
    tryApi<DocumentList>(`/documents${queryString({ ...filters, page, size: SIZE })}`),
    countDocuments(),
  ]);
  const processing =
    counts !== null && counts.total > counts.done + counts.needsReview + counts.failed;

  return (
    <div className="space-y-6">
      <h1 className={title}>Documents</h1>
      {counts && <StatusOverview counts={counts} />}
      <form className={`${card} grid items-end gap-4 p-4 sm:grid-cols-3 lg:grid-cols-6`}>
        <label className="space-y-1.5">
          <span className={label}>Status</span>
          <select name="status" defaultValue={params.status ?? ""} className={input}>
            <option value="">Any</option>
            {STATUSES.map((status) => (
              <option key={status} value={status}>
                {statusLabel(status)}
              </option>
            ))}
          </select>
        </label>
        <label className="space-y-1.5">
          <span className={label}>Supplier</span>
          <input name="supplier" defaultValue={params.supplier} className={input} />
        </label>
        <label className="space-y-1.5">
          <span className={label}>Invoice number</span>
          <input name="invoice_number" defaultValue={params.invoice_number} className={input} />
        </label>
        <label className="space-y-1.5">
          <span className={label}>Dated from</span>
          <input type="date" name="from" defaultValue={params.from} className={input} />
        </label>
        <label className="space-y-1.5">
          <span className={label}>Dated to</span>
          <input type="date" name="to" defaultValue={params.to} className={input} />
        </label>
        <div className="flex items-center gap-4">
          <button type="submit" className={button}>
            Filter
          </button>
          <Link href="/documents" className={`${link} text-sm`}>
            Clear
          </Link>
        </div>
      </form>

      {error !== null && <p role="alert">{error}</p>}
      <AutoRefresh
        active={processing || Boolean(data?.items.some((item) => !isFinished(item.status)))}
      />
      {data && (
        <>
          {data.items.length === 0 ? (
            <EmptyState title="No documents match.">
              <Link href="/" className={link}>
                Upload some
              </Link>
            </EmptyState>
          ) : (
            // The key replays the row animation when the filters or page change.
            <DocumentTable key={queryString({ ...filters, page })} documents={data.items} />
          )}
          <p className={muted}>
            {data.total} {data.total === 1 ? "document" : "documents"}
          </p>
          <Pager
            page={page}
            pages={Math.ceil(data.total / SIZE)}
            href={(next) => `/documents${queryString({ ...filters, page: next })}`}
          />
        </>
      )}
    </div>
  );
}
