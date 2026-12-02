import Link from "next/link";
import { notFound } from "next/navigation";

import { ActionButton } from "@/components/ActionButton";
import { AutoRefresh } from "@/components/AutoRefresh";
import { EmptyState } from "@/components/EmptyState";
import { FileBadge } from "@/components/FileBadge";
import { AlertIcon, CheckIcon, CrossIcon } from "@/components/Icons";
import { InvoiceEditor } from "@/components/InvoiceEditor";
import { Pager } from "@/components/Pager";
import { ProgressBar } from "@/components/ProgressBar";
import { SourceView } from "@/components/SourceView";
import { StageSteps } from "@/components/StageSteps";
import { StatusText } from "@/components/StatusText";
import { api } from "@/lib/api";
import { formatBytes, formatDateTime, isFinished, positiveInt, queryString } from "@/lib/format";
import type { CrossCheck, DocumentDetail, ResultResponse, TextResponse } from "@/lib/types";
import { buttonQuiet, card, label, link, muted, td, th } from "@/lib/ui";

type Params = Partial<Record<"index" | "n" | "review" | "view" | "p", string>>;

const HISTORY_DOTS: Record<string, string> = {
  completed: "bg-good",
  failed: "bg-bad",
  retrying: "bg-warn",
};

function CrossChecks({ checks }: { checks: CrossCheck[] }) {
  if (checks.length === 0) return null;
  return (
    <section className={`${card} space-y-3 p-4`}>
      <h3 className={label}>Cross-verification</h3>
      <ul className="space-y-2 text-sm">
        {checks.map((check, index) => {
          if (check.result === "no_counterpart") {
            return (
              <li key={index} className={muted}>
                No other document has this invoice number.
              </li>
            );
          }
          const matches = check.result === "match";
          const Mark = matches ? CheckIcon : CrossIcon;
          return (
            <li
              key={index}
              className={`rounded-lg border px-3 py-2 ${
                matches ? "border-good/30 bg-good-soft" : "border-bad/30 bg-bad-soft"
              }`}
            >
              <span className="flex flex-wrap items-center gap-1.5">
                <Mark className={`size-4 ${matches ? "text-good" : "text-bad"}`} />
                {matches ? "Matches " : "Differs from "}
                <Link href={`/documents/${check.other_document_id}`} className={link}>
                  {check.other_filename}
                </Link>
              </span>
              {check.differences.map((difference) => (
                <p key={difference.field} className="mt-1 pl-6 text-neutral-600">
                  {difference.field.replaceAll("_", " ")}: {difference.this} here,{" "}
                  {difference.other} there
                </p>
              ))}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

export default async function DocumentPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<Params>;
}) {
  const { id } = await params;
  if (!/^[0-9a-f-]{36}$/i.test(id)) notFound();
  const query = await searchParams;
  const reviewOnly = query.review === "1";
  const position = positiveInt(query.n, 1);
  // A link from search names an invoice; otherwise invoices are paged through in order.
  const index = reviewOnly ? undefined : positiveInt(query.index, 1);

  const [document, result] = await Promise.all([
    api<DocumentDetail>(`/documents/${id}`),
    api<ResultResponse>(
      `/documents/${id}/result${queryString({
        size: 1,
        page: reviewOnly ? position : index,
        review_only: reviewOnly ? "true" : undefined,
      })}`,
    ),
  ]);
  const invoice = result.invoices[0];

  const previewable = ["pdf", "png", "jpg"].includes(document.file_type);
  const view = query.view === "text" || !previewable ? "text" : "file";
  const sourcePage = Math.min(
    positiveInt(query.p, invoice?.page_start ?? 1),
    document.page_count || 1,
  );
  const text = await api<TextResponse>(`/documents/${id}/text?size=1&page=${sourcePage}`);

  const base = `/documents/${id}`;
  const invoiceParams = reviewOnly
    ? { review: "1", n: position }
    : { index: query.index ? index : undefined };
  const processing = !isFinished(document.status);

  return (
    <div className="space-y-6">
      <AutoRefresh active={processing} every={1000} />
      <header className={`${card} space-y-3 p-5`}>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
          <FileBadge name={document.filename} size="large" />
          <div className="min-w-0 space-y-1">
            <div className="flex flex-wrap items-center gap-3">
              <h1 className="min-w-0 break-all text-2xl font-bold">{document.filename}</h1>
              <StatusText status={document.status} />
            </div>
            <p className={muted}>
              {document.file_type.toUpperCase()}
              {document.size_bytes !== null && ` · ${formatBytes(document.size_bytes)}`}
              {document.page_count !== null && ` · ${document.page_count} pages`}
              {` · uploaded ${formatDateTime(document.uploaded_at)}`}
            </p>
          </div>
          <span className="ml-auto">
            {!processing && (
              <ActionButton path={`documents/${id}/reprocess`} label="Reprocess" />
            )}
          </span>
        </div>
        {processing && (
          <div className="space-y-3">
            <StageSteps status={document.status} />
            <ProgressBar percent={document.progress} label="Processing progress" />
          </div>
        )}
        {document.error && (
          <p
            role="alert"
            className="flex items-center gap-2 rounded-lg border border-bad/30 bg-bad-soft px-3 py-2 text-sm"
          >
            <AlertIcon className="size-4 text-bad" />
            <span>
              {document.error} <span className={muted}>{document.error_code}</span>
            </span>
          </p>
        )}
      </header>

      <div className="grid gap-6 lg:grid-cols-2">
        <SourceView
          document={document}
          text={text}
          view={view}
          page={sourcePage}
          href={(nextView, nextPage) =>
            `${base}${queryString({ ...invoiceParams, view: nextView, p: nextPage })}`
          }
        />

        <section className="space-y-4" aria-label="Extracted invoice">
          {result.invoice_count > 1 && (
            <div className={`${card} flex flex-wrap items-center gap-x-6 gap-y-3 p-3`}>
              <Pager
                unit={reviewOnly ? "To review" : "Invoice"}
                page={reviewOnly ? position : index!}
                pages={result.total === 0 ? 0 : reviewOnly ? result.total : result.invoice_count}
                href={(next) =>
                  `${base}${queryString(reviewOnly ? { review: "1", n: next } : { index: next })}`
                }
              />
              {!reviewOnly && (
                <form className="flex items-center gap-2 text-sm">
                  <label htmlFor="index" className={muted}>
                    Go to
                  </label>
                  <input
                    id="index"
                    name="index"
                    type="number"
                    min={1}
                    max={result.invoice_count}
                    className="w-20 rounded-lg border border-neutral-200 px-2 py-1 outline-none focus:border-brand-500 focus:ring-4 focus:ring-brand-100"
                  />
                </form>
              )}
              <Link
                href={reviewOnly ? base : `${base}?review=1`}
                className={`${buttonQuiet} ml-auto`}
              >
                {reviewOnly ? "Show all invoices" : `Review only (${result.review_count})`}
              </Link>
            </div>
          )}

          {invoice ? (
            // The key replays the entrance animation when moving between invoices.
            <div key={invoice.extraction_id} className="animate-rise space-y-4">
              <p className={`${muted} flex flex-wrap items-center gap-2`}>
                <span>
                  Invoice {invoice.invoice_index} of {result.invoice_count} · version{" "}
                  {invoice.version}
                  {invoice.page_start !== null &&
                    ` · pages ${invoice.page_start}–${invoice.page_end}`}
                </span>
                {invoice.needs_review && (
                  <span className="rounded-full bg-warn-soft px-2.5 py-0.5 text-xs font-semibold text-neutral-800">
                    needs review
                  </span>
                )}
              </p>
              <InvoiceEditor documentId={id} invoice={invoice} />
              <CrossChecks checks={invoice.cross_checks} />
            </div>
          ) : (
            <EmptyState
              title={
                processing
                  ? "Extraction is still running."
                  : reviewOnly
                    ? "No invoice in this document needs review."
                    : "No invoice data was extracted."
              }
            />
          )}
        </section>
      </div>

      <details className={`${card} p-4`}>
        <summary className="cursor-pointer text-sm font-semibold text-brand-700">
          Processing history
        </summary>
        <div className="overflow-x-auto">
          <table className="mt-3 w-full border-collapse">
            <thead>
              <tr className="border-b border-brand-100">
                <th className={th}>Time</th>
                <th className={th}>Stage</th>
                <th className={th}>Result</th>
                <th className={th}>Duration</th>
                <th className={th}>Message</th>
              </tr>
            </thead>
            <tbody>
              {document.history.map((entry, row) => (
                <tr key={row} className="border-b border-brand-50 last:border-0">
                  <td className={`${td} whitespace-nowrap text-neutral-500`}>
                    {formatDateTime(entry.created_at)}
                  </td>
                  <td className={td}>{entry.stage}</td>
                  <td className={td}>
                    <span className="inline-flex items-center gap-2">
                      <span
                        aria-hidden
                        className={`size-2 rounded-full ${HISTORY_DOTS[entry.status] ?? "bg-busy"}`}
                      />
                      {entry.status}
                    </span>
                  </td>
                  <td className={`${td} tabular-nums`}>
                    {entry.duration_ms === null ? "—" : `${entry.duration_ms} ms`}
                  </td>
                  <td className={td}>{entry.error ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}
