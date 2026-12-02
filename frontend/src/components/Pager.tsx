import Link from "next/link";

import { buttonQuiet, muted } from "@/lib/ui";

const OFF =
  "inline-flex cursor-default items-center rounded-full border border-neutral-200 px-4 py-1.5 text-sm text-neutral-300";

export function Pager({
  page,
  pages,
  href,
  unit = "Page",
}: {
  page: number;
  pages: number;
  href: (page: number) => string;
  unit?: string;
}) {
  if (pages <= 1) return null;
  return (
    <nav className="flex flex-wrap items-center gap-3 text-sm" aria-label={`${unit} navigation`}>
      {page > 1 ? (
        <Link href={href(page - 1)} className={buttonQuiet}>
          Previous
        </Link>
      ) : (
        <span className={OFF}>Previous</span>
      )}
      <span className={muted}>
        {unit} {page} of {pages}
      </span>
      {page < pages ? (
        <Link href={href(page + 1)} className={buttonQuiet}>
          Next
        </Link>
      ) : (
        <span className={OFF}>Next</span>
      )}
    </nav>
  );
}
