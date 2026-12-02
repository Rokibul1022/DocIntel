import { CheckIcon } from "@/components/Icons";
import { STAGES, stageIndex } from "@/lib/visual";

/** The four processing stages, showing which are finished and which is running. */
export function StageSteps({ status }: { status: string }) {
  const current = stageIndex(status);
  return (
    <ol className="flex flex-wrap items-center gap-y-2" aria-label="Processing stages">
      {STAGES.map((stage, index) => {
        const finished = index < current;
        const active = index === current;
        return (
          <li key={stage.status} className="flex items-center" aria-current={active || undefined}>
            <span
              className={`flex items-center gap-2 rounded-full px-3 py-1 text-xs font-semibold transition ${
                active
                  ? "bg-busy-soft text-sky-600 ring-1 ring-busy/40"
                  : finished
                    ? "bg-good-soft text-neutral-800"
                    : "bg-neutral-100 text-neutral-400"
              }`}
            >
              {finished ? (
                <CheckIcon className="size-3.5 text-good" />
              ) : (
                <span
                  aria-hidden
                  className={`size-2 rounded-full ${active ? "animate-pulse bg-busy" : "bg-neutral-300"}`}
                />
              )}
              {stage.label}
            </span>
            {index < STAGES.length - 1 && (
              <span
                aria-hidden
                className={`mx-1.5 h-0.5 w-6 rounded ${finished ? "bg-good" : "bg-neutral-200"}`}
              />
            )}
          </li>
        );
      })}
    </ol>
  );
}
