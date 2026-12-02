"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { send } from "@/lib/client";
import { buttonQuiet, muted } from "@/lib/ui";

/** A button that posts to the API and then refreshes the page data. */
export function ActionButton({ path, label }: { path: string; label: string }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run() {
    setBusy(true);
    setError(null);
    try {
      await send(path, { method: "POST" });
      router.refresh();
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <span className="inline-flex items-center gap-3">
      <button type="button" className={buttonQuiet} onClick={run} disabled={busy}>
        {busy ? "Working…" : label}
      </button>
      {error && (
        <span role="alert" className={muted}>
          {error}
        </span>
      )}
    </span>
  );
}
