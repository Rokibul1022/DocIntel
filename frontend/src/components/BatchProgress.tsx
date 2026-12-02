"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { FileBadge } from "@/components/FileBadge";
import { ProgressBar } from "@/components/ProgressBar";
import { StageSteps } from "@/components/StageSteps";
import { StatusText } from "@/components/StatusText";
import { send } from "@/lib/client";
import { isFinished } from "@/lib/format";
import type { Batch } from "@/lib/types";
import { card, link, muted } from "@/lib/ui";

const POLL_MS = 1000;

/** A circle and check mark that draw themselves when a batch finishes. */
function FinishedMark() {
  return (
    <svg viewBox="0 0 32 32" aria-hidden="true" className="size-8 animate-pop">
      <circle cx="16" cy="16" r="15" className="fill-good" />
      <path
        d="m9 16.5 5 5 9-10"
        pathLength={1}
        strokeDasharray={1}
        className="animate-draw fill-none stroke-white"
        strokeWidth="3.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/** Poll one upload batch every second until every file has finished. */
export function BatchProgress({ batchId }: { batchId: string }) {
  const [batch, setBatch] = useState<Batch | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const next = await send<Batch>(`batches/${batchId}`);
        if (!active) return;
        setBatch(next);
        setError(null);
        if (next.done) return;
      } catch (failure) {
        if (!active) return;
        setError((failure as Error).message);
      }
      timer = setTimeout(poll, POLL_MS);
    }
    poll();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [batchId]);

  if (!batch) return <p className={`${muted} animate-pulse`}>{error ?? "Loading progress…"}</p>;
  return (
    <section className={`${card} animate-rise space-y-4 p-5`} aria-live="polite">
      <div className="flex items-center gap-3">
        {batch.done && <FinishedMark />}
        <span className="font-semibold">
          {batch.finished} of {batch.total} finished
        </span>
        <span className="ml-auto text-2xl font-bold tabular-nums text-brand-600">
          {batch.progress}%
        </span>
      </div>
      <ProgressBar percent={batch.progress} label="Batch progress" />
      {error && <p className={muted}>{error}</p>}
      <ul className="space-y-2">
        {batch.documents.map((document, index) => (
          <li
            key={document.id}
            className="stagger space-y-2 rounded-xl border border-brand-50 px-3 py-2.5 transition hover:border-brand-200 hover:bg-brand-50/40"
            style={{ "--i": index } as React.CSSProperties}
          >
            <div className="flex flex-wrap items-center gap-3">
              <FileBadge name={document.filename} />
              <Link href={`/documents/${document.id}`} className={`${link} min-w-0 break-all text-sm`}>
                {document.filename}
              </Link>
              <span className="ml-auto text-sm tabular-nums text-neutral-500">
                {document.status === "failed" ? "" : `${document.progress}%`}
              </span>
              <StatusText status={document.status} />
            </div>
            {!isFinished(document.status) && <StageSteps status={document.status} />}
            {document.error && <p className={muted}>{document.error}</p>}
          </li>
        ))}
      </ul>
    </section>
  );
}
