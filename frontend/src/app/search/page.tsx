import Link from "next/link";

import { EmptyState } from "@/components/EmptyState";
import { FileBadge } from "@/components/FileBadge";
import { SearchIcon } from "@/components/Icons";
import { StatusText } from "@/components/StatusText";
import { tryApi } from "@/lib/api";
import { highlightParts, money, queryString } from "@/lib/format";
import type { SearchResponse } from "@/lib/types";
import { button, card, gradientText, input, label, link, muted } from "@/lib/ui";

const MODES = [
  { value: "hybrid", label: "Hybrid" },
  { value: "keyword", label: "Keyword" },
  { value: "semantic", label: "Semantic" },
];

const MATCH_STYLES: Record<string, string> = {
  keyword: "bg-image/12 text-[#b04a12]",
  semantic: "bg-pdf/12 text-pdf",
};

type Params = Partial<Record<"q" | "mode" | "supplier" | "from" | "to", string>>;

export default async function SearchPage({ searchParams }: { searchParams: Promise<Params> }) {
  const params = await searchParams;
  const query = params.q?.trim() ?? "";
  const mode = MODES.some((m) => m.value === params.mode) ? params.mode! : "hybrid";
  const response = query
    ? await tryApi<SearchResponse>(
        `/search${queryString({
          q: query,
          mode,
          supplier: params.supplier,
          from: params.from,
          to: params.to,
        })}`,
      )
    : null;

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <h1 className="text-center text-4xl font-extrabold tracking-tight">
        <span className={gradientText}>Search</span>
      </h1>
      <form className={`${card} space-y-4 p-5`}>
        <div className="flex items-end gap-3">
          <label className="flex-1 space-y-1.5">
            <span className={label}>Search text</span>
            <input
              name="q"
              defaultValue={query}
              required
              maxLength={500}
              placeholder="An invoice number, a supplier, or something like “office furniture”"
              className={`${input} rounded-full px-5 py-3 text-base`}
            />
          </label>
          <button type="submit" className={`${button} py-3`}>
            <SearchIcon />
            Search
          </button>
        </div>
        <fieldset className="inline-flex gap-1 rounded-full bg-brand-50 p-1 text-sm">
          <legend className="sr-only">Search mode</legend>
          {MODES.map((option) => (
            <label key={option.value} className="cursor-pointer">
              <input
                type="radio"
                name="mode"
                value={option.value}
                defaultChecked={mode === option.value}
                className="peer sr-only"
              />
              <span className="block rounded-full px-4 py-1.5 font-medium text-neutral-500 transition peer-checked:bg-white peer-checked:text-brand-700 peer-checked:shadow-sm peer-focus-visible:ring-2 peer-focus-visible:ring-brand-500">
                {option.label}
              </span>
            </label>
          ))}
        </fieldset>
        <div className="grid gap-4 sm:grid-cols-3">
          <label className="space-y-1.5">
            <span className={label}>Supplier</span>
            <input name="supplier" defaultValue={params.supplier} className={input} />
          </label>
          <label className="space-y-1.5">
            <span className={label}>Dated from</span>
            <input type="date" name="from" defaultValue={params.from} className={input} />
          </label>
          <label className="space-y-1.5">
            <span className={label}>Dated to</span>
            <input type="date" name="to" defaultValue={params.to} className={input} />
          </label>
        </div>
      </form>

      {response?.error != null && <p role="alert">{response.error}</p>}
      {response?.data && response.data.results.length === 0 && <EmptyState title="No results." />}
      {response?.data && response.data.results.length > 0 && (
        <ol className="space-y-3">
          {response.data.results.map((result, position) => {
            const invoice = result.invoices[0];
            return (
              <li
                key={`${result.document_id}-${result.page_no}`}
                className={`${card} stagger flex gap-4 p-4 transition hover:-translate-y-0.5 hover:shadow-lg`}
                style={{ "--i": position } as React.CSSProperties}
              >
                <FileBadge name={result.filename} />
                <div className="min-w-0 flex-1 space-y-2">
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                    <Link
                      href={`/documents/${result.document_id}${queryString({
                        index: invoice?.invoice_index,
                        p: result.page_no,
                      })}`}
                      className={`${link} break-all`}
                    >
                      {result.filename}
                    </Link>
                    <span className={muted}>page {result.page_no}</span>
                    {result.matched.map((kind) => (
                      <span
                        key={kind}
                        className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${MATCH_STYLES[kind] ?? "bg-brand-100"}`}
                      >
                        {kind}
                      </span>
                    ))}
                    <span className="ml-auto">
                      <StatusText status={result.status} />
                    </span>
                  </div>
                  <p className="text-sm leading-relaxed">
                    {highlightParts(result.snippet).map((part, index) =>
                      part.match ? (
                        <mark key={index} className="rounded bg-[#ffe39a] px-0.5">
                          {part.text}
                        </mark>
                      ) : (
                        <span key={index}>{part.text}</span>
                      ),
                    )}
                  </p>
                  {result.invoices.map((item) => (
                    <p key={item.invoice_index} className={muted}>
                      {[
                        item.invoice_number,
                        item.supplier_name,
                        item.invoice_date,
                        item.total && money(item.total, item.currency),
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </p>
                  ))}
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}
