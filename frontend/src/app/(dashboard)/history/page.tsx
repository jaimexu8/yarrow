'use client';

import Link from 'next/link';
import { History, Upload } from 'lucide-react';
import { batchSummary } from '@/components/documents/BatchProgressPanel';
import { Alert } from '@/components/ui/Alert';
import { Button } from '@/components/ui/Button';
import { Spinner } from '@/components/ui/Spinner';
import { cn } from '@/lib/cn';
import {
  STATUS_LABELS,
  fileCount,
  formatUploadDate,
  parseApiDate,
  type BatchProgress,
  type DocumentStatus,
} from '@/lib/documents';
import { useBatchHistory } from '@/lib/useBatchHistory';

const CELL =
  'border-y border-slate-200 bg-white px-3 py-3 sm:px-4 align-middle first:rounded-l-xl first:border-l last:rounded-r-xl last:border-r';
const HEAD = 'px-3 pb-1 text-left sm:px-4 text-xs font-medium text-slate-500';
const LINK =
  'font-medium text-slate-900 underline underline-offset-4 hover:text-slate-600 focus-visible:rounded focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-900';

const ORDER: DocumentStatus[] = [
  'queued',
  'processing',
  'completed',
  'failed',
  'canceled',
];

const DOT_COLORS: Record<DocumentStatus, string> = {
  queued: 'bg-slate-300',
  processing: 'bg-sky-500',
  completed: 'bg-emerald-500',
  failed: 'bg-red-500',
  canceled: 'bg-amber-400',
};

/**
 * Upload History (US-114): the user's previous upload batches, newest
 * first, with when each was uploaded, how many files it had and how their
 * processing ended up. Each batch opens its own page.
 */
export default function UploadHistoryPage() {
  const {
    batches,
    total,
    hasMore,
    error,
    retry,
    loadMore,
    loadingMore,
    moreError,
  } = useBatchHistory();

  return (
    <div className="space-y-8">
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
          Upload History
        </h1>
        <p className="text-sm text-slate-600">
          Every batch of files you have uploaded, newest first. Open one to see
          its files.
        </p>
        <p className="text-sm text-slate-500">
          Only files sent from the Upload page are grouped into batches; your
          other documents are on the Dashboard.
        </p>
      </div>

      {error && (
        <Alert tone="error">
          Couldn&apos;t load your uploads ({error}){' '}
          <Button variant="link" onClick={retry}>
            Try again
          </Button>
        </Alert>
      )}

      {batches === null && !error ? (
        <LoadingRows />
      ) : batches && batches.length === 0 ? (
        <EmptyHistory />
      ) : batches ? (
        <>
          <table className="w-full border-separate border-spacing-y-2">
            <caption className="sr-only">Previous upload batches</caption>
            <thead>
              <tr>
                <th scope="col" className={HEAD}>
                  Uploaded
                </th>
                <th scope="col" className={HEAD}>
                  Files
                </th>
                <th scope="col" className={cn(HEAD, 'hidden sm:table-cell')}>
                  Processing
                </th>
              </tr>
            </thead>
            <tbody>
              {batches.map((batch) => (
                <BatchRow key={batch.batch_id} batch={batch} />
              ))}
            </tbody>
          </table>

          {moreError && (
            <Alert tone="error">
              Couldn&apos;t load more uploads ({moreError})
            </Alert>
          )}
          {hasMore && (
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-sm text-slate-500">
                Showing {batches.length} of {total} uploads
              </p>
              <Button
                variant="secondary"
                className="w-auto"
                onClick={loadMore}
                loading={loadingMore}
              >
                Show older uploads
              </Button>
            </div>
          )}
        </>
      ) : null}
    </div>
  );
}

function BatchRow({ batch }: { batch: BatchProgress }) {
  const uploaded = formatUploadDate(batch.created_at);
  return (
    <tr>
      <td className={cn(CELL, 'sm:whitespace-nowrap')}>
        <Link
          href={`/history/${batch.batch_id}`}
          className={cn(LINK, 'text-sm')}
        >
          {batch.created_at ? (
            <time dateTime={parseApiDate(batch.created_at).toISOString()}>
              {uploaded}
            </time>
          ) : (
            uploaded
          )}
        </Link>
        <p className="mt-0.5 text-xs text-slate-500 sm:hidden">
          {batchSummary(batch)}
        </p>
      </td>
      <td className={cn(CELL, 'whitespace-nowrap text-sm text-slate-700')}>
        {fileCount(batch.total)}
      </td>
      <td className={cn(CELL, 'hidden w-full sm:table-cell')}>
        <p className="text-sm text-slate-700">{batchSummary(batch)}</p>
        <ul className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs">
          {ORDER.filter((status) => batch[status] > 0).map((status) => (
            <li key={status} className="flex items-center gap-1.5">
              <span
                aria-hidden="true"
                className={cn('h-2 w-2 rounded-full', DOT_COLORS[status])}
              />
              <span className="text-slate-500">{STATUS_LABELS[status]}</span>
              <span className="font-medium tabular-nums text-slate-900">
                {batch[status]}
              </span>
            </li>
          ))}
        </ul>
      </td>
    </tr>
  );
}

function LoadingRows() {
  return (
    <div aria-busy="true" className="space-y-2">
      <span className="sr-only">
        <Spinner label="Loading your uploads" />
      </span>
      {[0, 1, 2].map((row) => (
        <div
          key={row}
          aria-hidden="true"
          className="flex animate-pulse items-center gap-4 rounded-xl border border-slate-200 bg-white px-4 py-4"
        >
          <div className="h-3 w-1/4 rounded bg-slate-200" />
          <div className="h-3 w-16 rounded bg-slate-100" />
          <div className="h-3 flex-1 rounded bg-slate-100" />
        </div>
      ))}
    </div>
  );
}

function EmptyHistory() {
  return (
    <div className="flex flex-col items-center rounded-xl border border-dashed border-slate-300 bg-white px-6 py-14 text-center">
      <span className="flex size-11 items-center justify-center rounded-full bg-slate-100 text-slate-500">
        <History aria-hidden="true" className="size-5" />
      </span>
      <h2 className="mt-4 text-base font-semibold text-slate-900">
        No uploads yet
      </h2>
      <p className="mt-1 max-w-sm text-sm text-slate-600">
        Each time you upload files, the batch is listed here with its date and
        how processing went.
      </p>
      <Link
        href="/upload"
        className="mt-5 inline-flex items-center gap-2 rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-medium text-white hover:bg-slate-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-900"
      >
        <Upload aria-hidden="true" className="size-4" />
        Upload files
      </Link>
    </div>
  );
}
