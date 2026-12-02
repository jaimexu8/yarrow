'use client';

import Link from 'next/link';
import { ArrowLeft, FileText } from 'lucide-react';
import { batchSummary } from '@/components/documents/BatchProgressPanel';
import { Alert } from '@/components/ui/Alert';
import { StatusBadge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Spinner } from '@/components/ui/Spinner';
import { cn } from '@/lib/cn';
import {
  formatUploadDate,
  isBatchOpen,
  parseApiDate,
  type BatchDocument,
} from '@/lib/documents';
import { useBatchDocuments } from '@/lib/useBatchDocuments';

const CELL =
  'border-y border-slate-200 bg-white px-3 py-3 sm:px-4 align-middle first:rounded-l-xl first:border-l last:rounded-r-xl last:border-r';
const HEAD = 'px-3 pb-1 text-left sm:px-4 text-xs font-medium text-slate-500';
const LINK =
  'underline-offset-4 hover:underline focus-visible:rounded focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-900';

/**
 * One upload batch (US-114): each of its files with its processing status
 * and a link to the document. The list re-reads itself while any file is
 * still queued or processing and stops once they are all final, so a status
 * change shows up without uploading again or reloading the page.
 */
export function BatchDetail({ batchId }: { batchId: string }) {
  const { batch, error, gone, hasMore, loadMore, loadingMore, moreError } =
    useBatchDocuments(batchId);
  const summary = batch?.summary ?? null;

  return (
    <div className="space-y-8">
      <div className="space-y-3">
        <Link
          href="/history"
          className={cn(
            LINK,
            'inline-flex items-center gap-1.5 text-sm text-slate-600 hover:text-slate-900'
          )}
        >
          <ArrowLeft aria-hidden="true" className="size-4" />
          Upload History
        </Link>
        <div className="space-y-1">
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
            {batch
              ? `Upload from ${formatUploadDate(batch.created_at)}`
              : 'Upload'}
          </h1>
          {/* Polite, so a file finishing is announced without interrupting. */}
          <p aria-live="polite" className="text-sm text-slate-600">
            {summary && summary.total > 0 && (
              <>
                {batchSummary(summary)}
                {isBatchOpen(summary) && (
                  <span className="text-slate-500">
                    {' '}
                    · Updating automatically
                  </span>
                )}
              </>
            )}
          </p>
        </div>
      </div>

      {gone ? (
        <NotFound />
      ) : (
        <>
          {error && (
            <Alert tone="error">
              {batch
                ? `Couldn't refresh this upload (${error}). Trying again shortly.`
                : `Couldn't load this upload (${error}). Trying again shortly.`}
            </Alert>
          )}
          {batch === null ? (
            !error && <LoadingRows />
          ) : batch.documents.length === 0 ? (
            <NoFilesLeft />
          ) : (
            <table className="w-full border-separate border-spacing-y-2">
              <caption className="sr-only">Files in this upload</caption>
              <thead>
                <tr>
                  <th scope="col" className={HEAD}>
                    File
                  </th>
                  <th scope="col" className={HEAD}>
                    Status
                  </th>
                </tr>
              </thead>
              <tbody>
                {batch.documents.map((doc) => (
                  <FileRow key={doc.id} doc={doc} />
                ))}
              </tbody>
            </table>
          )}
          {moreError && (
            <Alert tone="error">
              Couldn&apos;t load more files ({moreError})
            </Alert>
          )}
          {batch && hasMore && (
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-sm text-slate-500">
                Showing {batch.documents.length} of {batch.summary.total} files
              </p>
              <Button
                variant="secondary"
                className="w-auto"
                onClick={loadMore}
                loading={loadingMore}
              >
                Show more files
              </Button>
            </div>
          )}
        </>
      )}
    </div>
  );
}

function FileRow({ doc }: { doc: BatchDocument }) {
  return (
    <tr>
      <td className={cn(CELL, 'w-full max-w-0')}>
        <div className="flex min-w-0 items-center gap-3">
          <FileText
            aria-hidden="true"
            className="hidden size-5 shrink-0 text-slate-400 sm:block"
          />
          <div className="min-w-0">
            <Link
              href={`/documents/${doc.id}`}
              className={cn(
                LINK,
                'block truncate text-sm font-medium text-slate-900'
              )}
            >
              {doc.filename}
            </Link>
            {doc.created_at && (
              <p className="truncate text-xs text-slate-500">
                Uploaded{' '}
                <time dateTime={parseApiDate(doc.created_at).toISOString()}>
                  {formatUploadDate(doc.created_at)}
                </time>
              </p>
            )}
            {doc.error_message && (
              <p className="mt-0.5 text-xs text-red-700">{doc.error_message}</p>
            )}
          </div>
        </div>
      </td>
      <td className={cn(CELL, 'whitespace-nowrap')}>
        <StatusBadge status={doc.status} />
      </td>
    </tr>
  );
}

function LoadingRows() {
  return (
    <div aria-busy="true" className="space-y-2">
      <span className="sr-only">
        <Spinner label="Loading this upload" />
      </span>
      {[0, 1, 2].map((row) => (
        <div
          key={row}
          aria-hidden="true"
          className="flex animate-pulse items-center gap-4 rounded-xl border border-slate-200 bg-white px-4 py-4"
        >
          <div className="size-5 rounded bg-slate-100" />
          <div className="h-3 flex-1 rounded bg-slate-200" />
          <div className="h-5 w-20 rounded-full bg-slate-100" />
        </div>
      ))}
    </div>
  );
}

function NotFound() {
  return (
    <div className="rounded-xl border border-dashed border-slate-300 bg-white px-6 py-14 text-center">
      <h2 className="text-base font-semibold text-slate-900">
        Upload not found
      </h2>
      <p className="mx-auto mt-1 max-w-sm text-sm text-slate-600">
        This upload doesn&apos;t exist or isn&apos;t yours.{' '}
        <Link
          href="/history"
          className={cn(LINK, 'font-medium text-slate-900 underline')}
        >
          Back to Upload History
        </Link>
      </p>
    </div>
  );
}

function NoFilesLeft() {
  return (
    <div className="rounded-xl border border-dashed border-slate-300 bg-white px-6 py-14 text-center">
      <h2 className="text-base font-semibold text-slate-900">
        No files left in this upload
      </h2>
      <p className="mx-auto mt-1 max-w-sm text-sm text-slate-600">
        Its files were deleted. Recently deleted files can still be restored
        from the{' '}
        <Link
          href="/trash"
          className={cn(LINK, 'font-medium text-slate-900 underline')}
        >
          Trash
        </Link>
        .
      </p>
    </div>
  );
}
