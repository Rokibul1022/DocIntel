import { card } from "@/lib/ui";

/** A friendly placeholder with a small floating illustration. */
export function EmptyState({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <div className={`${card} flex animate-rise flex-col items-center gap-3 px-6 py-10 text-center`}>
      <svg viewBox="0 0 120 90" aria-hidden="true" className="h-20 animate-float">
        <rect x="20" y="14" width="52" height="66" rx="8" fill="#e8e2ff" transform="rotate(-8 46 47)" />
        <rect x="46" y="8" width="52" height="68" rx="8" fill="#fff" stroke="#6a4ce2" strokeWidth="2.5" />
        <path d="M58 26h28M58 38h28M58 50h16" stroke="#d4c9ff" strokeWidth="4" strokeLinecap="round" />
        <circle cx="92" cy="66" r="13" fill="#00b894" />
        <path d="m86 66 4.5 4.5 8-8" fill="none" stroke="#fff" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      <p className="font-semibold">{title}</p>
      {children && <div className="text-sm text-neutral-500">{children}</div>}
    </div>
  );
}
