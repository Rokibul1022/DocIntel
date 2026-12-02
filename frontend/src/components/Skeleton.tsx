import { card } from "@/lib/ui";

/** Shimmering placeholder rows shown while a list page loads. */
export function Skeleton({ rows = 5 }: { rows?: number }) {
  return (
    <div className="space-y-6" role="status" aria-label="Loading">
      <div className="h-9 w-56 animate-pulse rounded-lg bg-brand-100" />
      <div className={`${card} divide-y divide-brand-50`}>
        {Array.from({ length: rows }, (_, row) => (
          <div key={row} className="flex items-center gap-4 px-5 py-4">
            <div className="size-10 animate-pulse rounded-xl bg-brand-100" />
            <div className="relative h-3 flex-1 overflow-hidden rounded-full bg-neutral-100">
              <span className="absolute inset-0 animate-shimmer bg-linear-to-r from-transparent via-brand-100 to-transparent" />
            </div>
            <div className="h-6 w-24 animate-pulse rounded-full bg-neutral-100" />
          </div>
        ))}
      </div>
    </div>
  );
}
