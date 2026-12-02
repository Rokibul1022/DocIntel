"use client";

import { AlertIcon } from "@/components/Icons";
import { button, card, muted } from "@/lib/ui";

export default function ErrorPage({ reset }: { reset: () => void }) {
  return (
    <div className={`${card} mx-auto flex max-w-md animate-pop flex-col items-center gap-4 p-10 text-center`}>
      <span className="flex size-16 animate-float items-center justify-center rounded-full bg-bad-soft text-bad">
        <AlertIcon className="size-8" />
      </span>
      <h1 className="text-xl font-bold">Something went wrong</h1>
      <p className={muted}>The page could not be loaded. The API may be unavailable.</p>
      <button type="button" className={button} onClick={reset}>
        Try again
      </button>
    </div>
  );
}
