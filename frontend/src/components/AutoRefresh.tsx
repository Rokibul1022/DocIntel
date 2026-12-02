"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

/** Re-read server data at an interval while something is still processing. */
export function AutoRefresh({ active, every = 2000 }: { active: boolean; every?: number }) {
  const router = useRouter();
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => router.refresh(), every);
    return () => clearInterval(timer);
  }, [active, every, router]);
  return null;
}
