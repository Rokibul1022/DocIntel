import { ActionButton } from "@/components/ActionButton";
import { AutoRefresh } from "@/components/AutoRefresh";
import { DocumentTable } from "@/components/DocumentTable";
import { EmptyState } from "@/components/EmptyState";
import { AlertIcon, CrossIcon } from "@/components/Icons";
import { Pager } from "@/components/Pager";
import { tryApi } from "@/lib/api";
import { positiveInt, queryString } from "@/lib/format";
import type { DocumentList } from "@/lib/types";
import { muted, title } from "@/lib/ui";

const SIZE = 25;

function Count({ value, style }: { value: number; style: string }) {
  return (
    <span className={`animate-pop rounded-full px-3 py-0.5 text-sm font-bold text-neutral-800 ${style}`}>
      {value}
    </span>
  );
}

export default async function ReviewPage({
  searchParams,
}: {
  searchParams: Promise<{ page?: string; failed?: string }>;
}) {
  const params = await searchParams;
  const reviewPage = positiveInt(params.page, 1);
  const failedPage = positiveInt(params.failed, 1);
  const [review, failed] = await Promise.all([
    tryApi<DocumentList>(`/documents?status=needs_review&page=${reviewPage}&size=${SIZE}`),
    tryApi<DocumentList>(`/documents?status=failed&page=${failedPage}&size=${SIZE}`),
  ]);
  const href = (page: number, failedNext: number) =>
    `/review${queryString({ page, failed: failedNext })}`;

  return (
    <div className="space-y-12">
      {/* Always live: a reprocessed file leaves both lists until it finishes. */}
      <AutoRefresh active />
      <section className="space-y-4">
        <div className="flex items-center gap-3">
          <span className="flex size-11 items-center justify-center rounded-xl bg-warn-soft text-[#a86f00]">
            <AlertIcon className="size-6" />
          </span>
          <h1 className={title}>Needs review</h1>
          {Boolean(review.data?.total) && <Count value={review.data!.total} style="bg-warn-soft" />}
        </div>
        {review.error !== null && <p role="alert">{review.error}</p>}
        {review.data &&
          (review.data.total === 0 ? (
            <EmptyState title="Nothing is waiting for review." />
          ) : (
            <>
              <p className={muted}>{review.data.total} documents</p>
              <DocumentTable documents={review.data.items} />
              <Pager
                page={reviewPage}
                pages={Math.ceil(review.data.total / SIZE)}
                href={(page) => href(page, failedPage)}
              />
            </>
          ))}
      </section>

      <section className="space-y-4">
        <div className="flex flex-wrap items-center gap-3">
          <span className="flex size-11 items-center justify-center rounded-xl bg-bad-soft text-bad">
            <CrossIcon className="size-6" />
          </span>
          <h2 className="text-2xl font-bold tracking-tight">Failed</h2>
          {Boolean(failed.data?.total) && (
            <>
              <Count value={failed.data!.total} style="bg-bad-soft" />
              <span className="ml-auto">
                <ActionButton path="jobs/reprocess-failed" label="Reprocess all failed" />
              </span>
            </>
          )}
        </div>
        {failed.error !== null && <p role="alert">{failed.error}</p>}
        {failed.data &&
          (failed.data.total === 0 ? (
            <EmptyState title="No failed documents." />
          ) : (
            <>
              <DocumentTable documents={failed.data.items} reprocess />
              <Pager
                page={failedPage}
                pages={Math.ceil(failed.data.total / SIZE)}
                href={(page) => href(reviewPage, page)}
              />
            </>
          ))}
      </section>
    </div>
  );
}
