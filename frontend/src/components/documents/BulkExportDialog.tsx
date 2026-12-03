'use client';

import { useEffect, useId, useRef, useState } from 'react';
import { Alert } from '@/components/ui/Alert';
import { Button } from '@/components/ui/Button';
import { Modal } from '@/components/ui/Modal';
import type { DocumentStatus, DocumentSummary } from '@/lib/documents';
import { toApiError } from '@/lib/errors';
import {
  blockedDocumentsFromError,
  EXPORT_FORMAT_OPTIONS,
  exportDocumentsAsZip,
  MAX_BULK_EXPORT_DOCUMENTS,
  type ExportFormat,
} from '@/lib/export';

const BLOCKED_REASONS: Record<Exclude<DocumentStatus, 'completed'>, string> = {
  queued: 'Waiting to be processed',
  processing: 'Still being processed',
  failed: 'Processing failed',
  canceled: 'Processing was canceled',
};

/** Why a document in this status cannot be exported, or null if it can. */
export function exportBlockedReason(
  status: DocumentStatus | null
): string | null {
  if (status === 'completed') return null;
  return status ? BLOCKED_REASONS[status] : 'Has not been processed yet';
}

function plural(count: number): string {
  return count === 1 ? 'document' : 'documents';
}

// which document it was is never said: the server does not say either.
const STALE_MESSAGE =
  'A selected document is no longer available. It may have been deleted or may no longer be yours to export. Close this dialog and select the documents again.';

/**
 * Exports the selected documents as one ZIP in a chosen format. Only the
 * user's own, finished documents can be exported together, so any others are
 * listed with the reason and left out of the request instead of failing it.
 *
 * The selection is held as ids and each one's row is read from the library
 * as it is now. So a document that finishes processing while the dialog is
 * open becomes exportable, and one that a refresh removed is reported as
 * gone instead of quietly dropping out of the export.
 */
export function BulkExportDialog({
  documentIds,
  library,
  currentUserId = null,
  visibleIds,
  onClose,
  onStale,
  onRefresh,
}: {
  /** The ids that were selected when the dialog was opened. */
  documentIds: string[];
  /** The library's current documents, updated as it refreshes. */
  library: DocumentSummary[];
  /** The signed-in user, to tell their own documents from shared ones. */
  currentUserId?: string | null;
  /**
   * The rows the library is showing under its current folder and filters.
   * A selected document outside it is still exported, and is named here so
   * that is not a surprise.
   */
  visibleIds?: ReadonlySet<string>;
  onClose: () => void;
  /**
   * Called once when one of the selected documents turns out to be gone (the
   * server said so, or a refresh no longer lists it), so the library can be
   * loaded again and the selection started over.
   */
  onStale?: () => void;
  /**
   * Called when the server refused a document the library showed as
   * finished: the library is out of date and should be loaded again.
   */
  onRefresh?: () => void;
}) {
  const [format, setFormat] = useState<ExportFormat>('markdown');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // documents the server refused as unfinished while the library still
  // showed them as finished, with the server's reason, and the library
  // response that was on screen then. the refusal only stands against that
  // response: once the library has been loaded again, what it says counts,
  // even if it says the same as before.
  const [refusal, setRefusal] = useState<{
    against: DocumentSummary[];
    reasons: Record<string, string>;
  } | null>(null);
  // set once the server said a selected document is gone.
  const [refusedAsGone, setRefusedAsGone] = useState(false);
  const groupName = useId();

  if (refusal && refusal.against !== library) setRefusal(null);
  const refused = refusal?.against === library ? refusal.reasons : {};

  const byId = new Map(library.map((doc) => [doc.id, doc]));
  const chosen = new Set(documentIds);
  // in the library's order, as the rows appear behind the dialog.
  const present = library.filter((doc) => chosen.has(doc.id));
  // a refresh no longer lists one of the selected documents.
  const missing = documentIds.some((id) => !byId.has(id));
  const stale = refusedAsGone || missing;

  // the server only bundles the user's own documents; one that is shared
  // with them would fail the whole request, so it is left out and said so.
  const shared: DocumentSummary[] = [];
  const blocked: { id: string; filename: string; reason: string }[] = [];
  const ready: DocumentSummary[] = [];
  for (const doc of present) {
    if (
      currentUserId != null &&
      doc.owner_id != null &&
      doc.owner_id !== currentUserId
    ) {
      shared.push(doc);
      continue;
    }
    const reason = exportBlockedReason(doc.status) ?? refused[doc.id] ?? null;
    if (reason) blocked.push({ id: doc.id, filename: doc.filename, reason });
    else ready.push(doc);
  }
  const own = present.length - shared.length;
  const hidden = visibleIds
    ? ready.filter((doc) => !visibleIds.has(doc.id))
    : [];
  const tooMany = ready.length > MAX_BULK_EXPORT_DOCUMENTS;
  const canExport = ready.length > 0 && !tooMany && !stale;
  // a selection that has gone stale outranks whatever went wrong before it.
  const shownError = stale ? STALE_MESSAGE : error;

  // tell the library once, however the selection was found to be stale.
  const reported = useRef(false);
  function reportStale() {
    if (reported.current) return;
    reported.current = true;
    onStale?.();
  }
  const reportStaleRef = useRef(reportStale);
  useEffect(() => {
    reportStaleRef.current = reportStale;
  });
  // a refresh dropped a selected row while the dialog was open or opening.
  useEffect(() => {
    if (missing) reportStaleRef.current();
  }, [missing]);

  async function runExport() {
    if (!canExport || busy) return;
    setBusy(true);
    setError(null);
    try {
      await exportDocumentsAsZip(
        ready.map((doc) => doc.id),
        format
      );
      onClose();
    } catch (err) {
      const named = blockedDocumentsFromError(err);
      if (named.length > 0) {
        setRefusal({
          against: library,
          reasons: Object.fromEntries(
            named.map((item) => [item.document_id, item.reason])
          ),
        });
        // the library is behind the server. load it again; the refusal
        // above gives way to whatever the fresh list says.
        onRefresh?.();
      }
      const apiError = toApiError(err);
      if (apiError.code === 'DOCUMENTS_NOT_FOUND') {
        setRefusedAsGone(true);
        reportStale();
      } else {
        setError(apiError.message);
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open
      onClose={onClose}
      dismissible={!busy}
      title={`Export ${documentIds.length} ${plural(documentIds.length)}`}
      footer={
        <>
          <Button
            variant="secondary"
            className="sm:w-auto"
            onClick={onClose}
            disabled={busy}
          >
            {stale ? 'Close' : 'Cancel'}
          </Button>
          <Button
            className="sm:w-auto"
            onClick={() => void runExport()}
            disabled={!canExport}
            loading={busy}
            data-autofocus
          >
            {busy
              ? 'Preparing ZIP…'
              : canExport
                ? `Export ${ready.length} ${plural(ready.length)}`
                : 'Export'}
          </Button>
        </>
      }
    >
      <p>
        The extracted content of each document is saved in the format you
        choose, and the files are downloaded together as one ZIP.
      </p>

      <fieldset className="mt-4" disabled={busy}>
        <legend className="text-sm font-medium text-slate-900">Format</legend>
        <div className="mt-2 space-y-1.5">
          {EXPORT_FORMAT_OPTIONS.map((option) => (
            <label
              key={option.format}
              className="flex items-center gap-2 text-sm text-slate-700"
            >
              <input
                type="radio"
                name={groupName}
                value={option.format}
                checked={format === option.format}
                onChange={() => setFormat(option.format)}
                className="border-slate-300 text-slate-900 focus:ring-slate-900"
              />
              {option.label}
            </label>
          ))}
        </div>
      </fieldset>

      {format === 'csv' && (
        <p className="mt-3 text-sm text-slate-600">
          CSV contains tables only. A document without tables is still included,
          as an empty file.
        </p>
      )}

      {blocked.length > 0 && (
        <Alert className="mt-4" tone="warning">
          <p>
            {ready.length === 0
              ? `Only documents that have finished processing can be exported, and none of the selected ${plural(own)} ${own === 1 ? 'has' : 'have'}:`
              : `Only documents that have finished processing can be exported. ${blocked.length} of the selected documents will be left out:`}
          </p>
          <ul
            aria-label="Documents that cannot be exported"
            className="mt-2 max-h-40 space-y-1 overflow-y-auto"
          >
            {blocked.map((item) => (
              <li key={item.id} className="break-words">
                <span className="font-medium">{item.filename}</span>:{' '}
                {item.reason}
              </li>
            ))}
          </ul>
        </Alert>
      )}

      {shared.length > 0 && (
        <Alert className="mt-4" tone="warning">
          <p>
            {`Only your own documents can be exported together. ${shared.length} selected ${plural(shared.length)} shared with you will be left out; ${shared.length === 1 ? 'it' : 'they'} can still be exported one at a time:`}
          </p>
          <ul
            aria-label="Shared documents that cannot be exported together"
            className="mt-2 max-h-40 space-y-1 overflow-y-auto"
          >
            {shared.map((doc) => (
              <li key={doc.id} className="break-words font-medium">
                {doc.filename}
              </li>
            ))}
          </ul>
        </Alert>
      )}

      {hidden.length > 0 && (
        <Alert className="mt-4" tone="warning">
          <p>
            {`${hidden.length} selected ${plural(hidden.length)} not shown by the current folder or filter will also be exported:`}
          </p>
          <ul
            aria-label="Selected documents that are not shown"
            className="mt-2 max-h-40 space-y-1 overflow-y-auto"
          >
            {hidden.map((doc) => (
              <li key={doc.id} className="break-words font-medium">
                {doc.filename}
              </li>
            ))}
          </ul>
        </Alert>
      )}

      {tooMany && (
        <Alert className="mt-4" tone="warning">
          You can export up to {MAX_BULK_EXPORT_DOCUMENTS} documents at once,
          and {ready.length} are selected. Select fewer documents and try again.
        </Alert>
      )}

      {busy && (
        <p role="status" className="mt-4 text-sm text-slate-600">
          Preparing your ZIP. Large selections can take a moment.
        </p>
      )}

      {shownError && (
        <Alert className="mt-4" tone="error">
          {shownError}
        </Alert>
      )}
    </Modal>
  );
}
