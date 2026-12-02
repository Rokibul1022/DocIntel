import type { Metadata } from "next";
import Link from "next/link";

import { SparkIcon } from "@/components/Icons";
import { NavLinks } from "@/components/NavLinks";
import { gradientText } from "@/lib/ui";

import "./globals.css";

export const metadata: Metadata = {
  title: "DocIntel",
  description: "Invoice extraction, validation and search",
};

// Every page shows live data, so nothing is rendered at build time.
export const dynamic = "force-dynamic";

/** Soft colored shapes drifting slowly behind every page. */
function Backdrop() {
  return (
    <div aria-hidden className="pointer-events-none fixed inset-0 -z-10 overflow-hidden">
      <div className="absolute -left-32 -top-32 size-[28rem] animate-drift rounded-full bg-[radial-gradient(circle,#c9bcff_0%,transparent_68%)] opacity-60" />
      <div className="absolute -right-40 top-24 size-[30rem] animate-drift rounded-full bg-[radial-gradient(circle,#b6dcff_0%,transparent_68%)] opacity-60 [animation-delay:-8s]" />
      <div className="absolute -bottom-48 left-1/3 size-[32rem] animate-drift rounded-full bg-[radial-gradient(circle,#b8f0e0_0%,transparent_68%)] opacity-50 [animation-delay:-15s]" />
    </div>
  );
}

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased">
        <Backdrop />
        <header className="sticky top-0 z-20 border-b border-brand-100 bg-white/80 backdrop-blur">
          <nav className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-8 gap-y-2 px-4 py-3 sm:px-6">
            <Link href="/" className="group flex items-center gap-2.5">
              <span className="flex size-9 items-center justify-center rounded-xl bg-linear-to-br from-brand-500 to-sky-600 text-white shadow-md shadow-brand-200 transition group-hover:rotate-6 group-hover:scale-105">
                <SparkIcon className="size-5" />
              </span>
              <span className={`text-lg font-bold ${gradientText}`}>DocIntel</span>
            </Link>
            <NavLinks />
          </nav>
        </header>
        <main className="mx-auto max-w-7xl px-4 py-8 sm:px-6">{children}</main>
      </body>
    </html>
  );
}
