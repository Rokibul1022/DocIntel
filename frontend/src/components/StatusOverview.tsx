import Link from "next/link";

import { AlertIcon, CheckIcon, CrossIcon, StackIcon } from "@/components/Icons";
import { card } from "@/lib/ui";
import { segments } from "@/lib/visual";

export interface Counts {
  total: number;
  done: number;
  needsReview: number;
  failed: number;
}

/** Totals as tiles, and each status's share of all documents as one bar. */
export function StatusOverview({ counts }: { counts: Counts }) {
  const processing = Math.max(counts.total - counts.done - counts.needsReview - counts.failed, 0);
  const tiles = [
    { name: "All documents", value: counts.total, href: "/documents", icon: StackIcon, tone: "bg-brand-100 text-brand-700" },
    { name: "Done", value: counts.done, href: "/documents?status=done", icon: CheckIcon, tone: "bg-good-soft text-good" },
    { name: "Needs review", value: counts.needsReview, href: "/documents?status=needs_review", icon: AlertIcon, tone: "bg-warn-soft text-[#a86f00]" },
    { name: "Failed", value: counts.failed, href: "/documents?status=failed", icon: CrossIcon, tone: "bg-bad-soft text-bad" },
  ];
  const parts = segments([
    { key: "Done", count: counts.done },
    { key: "Processing", count: processing },
    { key: "Needs review", count: counts.needsReview },
    { key: "Failed", count: counts.failed },
  ]);
  const colors: Record<string, string> = {
    Done: "bg-good",
    Processing: "bg-busy",
    "Needs review": "bg-warn",
    Failed: "bg-bad",
  };

  return (
    <section aria-label="Overview" className="space-y-3">
      <ul className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {tiles.map(({ name, value, href, icon: Icon, tone }, index) => (
          <li key={name} className="stagger" style={{ "--i": index } as React.CSSProperties}>
            <Link
              href={href}
              className={`${card} flex items-center gap-4 p-4 transition hover:-translate-y-1 hover:shadow-lg`}
            >
              <span className={`flex size-11 items-center justify-center rounded-xl ${tone}`}>
                <Icon className="size-5" />
              </span>
              <span>
                <span className="block text-2xl font-bold">{value}</span>
                <span className="text-xs text-neutral-500">{name}</span>
              </span>
            </Link>
          </li>
        ))}
      </ul>
      {parts.length > 0 && (
        <div className={`${card} space-y-2 p-4`}>
          {/* Segments are separated by a gap, and the legend below repeats every number. */}
          <div className="flex h-3 origin-left animate-grow gap-0.5 overflow-hidden rounded-full">
            {parts.map((part) => (
              <span
                key={part.key}
                title={`${part.key}: ${part.count} (${Math.round(part.percent)}%)`}
                className={`${colors[part.key]} min-w-1 transition-all duration-700 hover:brightness-90`}
                style={{ width: `${part.percent}%` }}
              />
            ))}
          </div>
          <ul className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-neutral-600">
            {parts.map((part) => (
              <li key={part.key} className="flex items-center gap-1.5">
                <span aria-hidden className={`size-2.5 rounded-sm ${colors[part.key]}`} />
                {part.key} {part.count} ({Math.round(part.percent)}%)
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
