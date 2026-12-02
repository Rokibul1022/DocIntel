import { AlertIcon, CheckIcon, CrossIcon } from "@/components/Icons";
import { statusLabel } from "@/lib/format";
import { statusTone, type Tone } from "@/lib/visual";

const STYLES: Record<Tone, string> = {
  good: "bg-good-soft ring-good/30",
  warn: "bg-warn-soft ring-warn/40",
  bad: "bg-bad-soft ring-bad/30",
  busy: "bg-busy-soft ring-busy/30",
};

function Mark({ tone }: { tone: Tone }) {
  if (tone === "good") return <CheckIcon className="size-3.5 text-good" />;
  if (tone === "warn") return <AlertIcon className="size-3.5 text-[#a86f00]" />;
  if (tone === "bad") return <CrossIcon className="size-3.5 text-bad" />;
  return (
    <span aria-hidden className="relative flex size-2.5">
      <span className="absolute inline-flex size-full animate-ping rounded-full bg-busy opacity-60" />
      <span className="relative inline-flex size-2.5 rounded-full bg-busy" />
    </span>
  );
}

/** A status badge: color, icon and name together, so color is never the only signal. */
export function StatusText({ status }: { status: string }) {
  const tone = statusTone(status);
  return (
    <span
      className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 py-1 text-xs font-semibold text-neutral-800 ring-1 ring-inset ${STYLES[tone]}`}
    >
      <Mark tone={tone} />
      {statusLabel(status)}
    </span>
  );
}
