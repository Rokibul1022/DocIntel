import Link from "next/link";

import { ActionButton } from "@/components/ActionButton";
import { FileBadge } from "@/components/FileBadge";
import { ProgressBar } from "@/components/ProgressBar";
import { StatusText } from "@/components/StatusText";
import { formatDateTime, isFinished, money } from "@/lib/format";
import type { DocumentSummary } from "@/lib/types";
import { card, link, muted, td, th } from "@/lib/ui";

function Count({ count, name, style }: { count: number; name: string; style: string }) {
  if (count === 0) return null;
  return (
    <span className={`inline-block whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-semibold text-neutral-800 ${style}`}>
      {count} {name}
      {count > 1 ? "s" : ""}
    </span>
  );
}

function Issues({ document }: { document: DocumentSummary }) {
  if (document.error) return <span className={muted}>{document.error}</span>;
  if (!document.error_count && !document.warning_count) return <span className={muted}>—</span>;
  return (
    <span className="flex flex-wrap gap-1.5">
      <Count count={document.error_count} name="error" style="bg-bad-soft" />
      <Count count={document.warning_count} name="warning" style="bg-warn-soft" />
    </span>
  );
}

export function DocumentTable({
  documents,
  reprocess = false,
}: {
  documents: DocumentSummary[];
  reprocess?: boolean;
}) {
  return (
    <div className={`${card} overflow-x-auto`}>
      <table className="w-full border-collapse">
        <thead>
          <tr className="border-b border-brand-100 bg-brand-50/50">
            <th className={th}>File</th>
            <th className={th}>Status</th>
            <th className={th}>Invoice</th>
            <th className={th}>Supplier</th>
            <th className={th}>Date</th>
            <th className={th}>Total</th>
            <th className={th}>Issues</th>
            <th className={th}>Uploaded</th>
            {reprocess && <th className={th} />}
          </tr>
        </thead>
        <tbody>
          {documents.map((document, index) => (
            <tr
              key={document.id}
              className="stagger border-b border-brand-50 transition-colors last:border-0 hover:bg-brand-50/60"
              style={{ "--i": index } as React.CSSProperties}
            >
              <td className={td}>
                <span className="flex items-center gap-3">
                  <FileBadge name={document.filename} />
                  <Link href={`/documents/${document.id}`} className={link}>
                    {document.filename}
                  </Link>
                </span>
              </td>
              <td className={td}>
                <StatusText status={document.status} />
                {!isFinished(document.status) && (
                  <span className="mt-2 block w-28">
                    <ProgressBar percent={document.progress} label={`${document.filename} progress`} />
                  </span>
                )}
              </td>
              <td className={td}>
                <span className="whitespace-nowrap">{document.invoice?.invoice_number ?? "—"}</span>
                {document.invoice_count > 1 && (
                  <span className="ml-2 whitespace-nowrap rounded-full bg-brand-100 px-2 py-0.5 text-xs font-semibold text-brand-700">
                    +{document.invoice_count - 1} more
                  </span>
                )}
              </td>
              <td className={td}>{document.invoice?.supplier_name ?? "—"}</td>
              <td className={`${td} whitespace-nowrap`}>{document.invoice?.invoice_date ?? "—"}</td>
              <td className={`${td} whitespace-nowrap font-semibold tabular-nums`}>
                {money(document.invoice?.total ?? null, document.invoice?.currency ?? null)}
              </td>
              <td className={td}>
                <Issues document={document} />
              </td>
              <td className={`${td} whitespace-nowrap text-neutral-500`}>
                {formatDateTime(document.uploaded_at)}
              </td>
              {reprocess && (
                <td className={td}>
                  <ActionButton path={`documents/${document.id}/reprocess`} label="Reprocess" />
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
