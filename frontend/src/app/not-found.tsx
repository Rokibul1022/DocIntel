import Link from "next/link";

import { EmptyState } from "@/components/EmptyState";
import { link, title } from "@/lib/ui";

export default function NotFound() {
  return (
    <div className="mx-auto max-w-md space-y-4">
      <h1 className={`${title} text-center`}>Not found</h1>
      <EmptyState title="There is nothing at this address.">
        <Link href="/documents" className={link}>
          Back to documents
        </Link>
      </EmptyState>
    </div>
  );
}
