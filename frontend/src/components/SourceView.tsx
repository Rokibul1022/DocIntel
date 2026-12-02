import Link from "next/link";

import { Pager } from "@/components/Pager";
import type { DocumentDetail, TextResponse } from "@/lib/types";
import { card, link, muted } from "@/lib/ui";

const FRAME = "h-[75vh] w-full rounded-xl border border-brand-100 bg-white";

/** The original file where the browser can show it, otherwise the extracted text. */
export function SourceView({
  document,
  text,
  view,
  page,
  href,
}: {
  document: DocumentDetail;
  text: TextResponse | null;
  view: "file" | "text";
  page: number;
  href: (view: "file" | "text", page: number) => string;
}) {
  const fileUrl = `/api/backend/documents/${document.id}/file`;
  const previewable = ["pdf", "png", "jpg"].includes(document.file_type);
  const current = text?.pages[0];
  const tab = (active: boolean) =>
    `rounded-full px-3.5 py-1.5 font-medium transition ${
      active ? "bg-white text-brand-700 shadow-sm" : "text-neutral-500 hover:text-brand-700"
    }`;

  return (
    <section className={`${card} space-y-3 self-start p-4`} aria-label="Source document">
      <div className="flex flex-wrap items-center gap-4 text-sm">
        {previewable && (
          <span className="inline-flex gap-1 rounded-full bg-brand-50 p-1">
            <Link href={href("file", page)} className={tab(view === "file")}>
              Original
            </Link>
            <Link href={href("text", page)} className={tab(view === "text")}>
              Extracted text
            </Link>
          </span>
        )}
        <a href={fileUrl} download={document.filename} className={`${link} ml-auto`}>
          Download
        </a>
      </div>

      {view === "file" && previewable ? (
        document.file_type === "pdf" ? (
          // The key makes the frame reload when the page changes.
          <iframe
            key={page}
            src={`${fileUrl}#page=${page}&view=FitH`}
            title={document.filename}
            className={FRAME}
          />
        ) : (
          // A plain img: the file comes from the authenticated proxy, not a public asset.
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={fileUrl}
            alt={document.filename}
            className="w-full animate-rise rounded-xl border border-brand-100"
          />
        )
      ) : current ? (
        <>
          <p className={muted}>
            {current.sheet_name ? `Sheet ${current.sheet_name} · ` : ""}
            {current.method === "ocr"
              ? `Read by OCR${current.ocr_confidence === null ? "" : ` (${Math.round(current.ocr_confidence)}% confidence)`}`
              : current.method === "sheet"
                ? "Spreadsheet data"
                : "Digital PDF text"}
          </p>
          <pre
            key={page}
            className="max-h-[70vh] animate-rise overflow-auto whitespace-pre-wrap rounded-xl border border-brand-100 bg-brand-50/40 p-4 text-xs leading-relaxed"
          >
            {current.text || "(no text)"}
          </pre>
        </>
      ) : (
        <p className={muted}>No text has been extracted.</p>
      )}

      <Pager page={page} pages={document.page_count ?? 1} href={(next) => href(view, next)} />
    </section>
  );
}
