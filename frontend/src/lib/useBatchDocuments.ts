'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import {
  BATCH_FILES_PAGE_SIZE,
  getBatchDocuments,
  isBatchOpen,
  type BatchDocument,
  type BatchSummary,
} from './documents';
import { toApiError } from './errors';
import { useSessionToken } from './useSessionToken';

export const BATCH_POLL_INTERVAL_MS = 4000;
export const BATCH_RETRY_INTERVAL_MS = 8000;

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** What the detail view shows of a batch: the files read so far. */
export type BatchFiles = {
  batch_id: string;
  created_at: string | null;
  documents: BatchDocument[];
  /** Counts for every file of the batch, read or not. */
  summary: BatchSummary;
};

type Loaded = {
  /** Which batch and session these results are for. */
  forKey: string | null;
  batch: BatchFiles | null;
  error: string | null;
  gone: boolean;
};

const NOTHING: Loaded = { forKey: null, batch: null, error: null, gone: false };

/** Whether a file can still change on its own. */
function isWaiting(doc: BatchDocument): boolean {
  return (
    doc.status !== 'completed' &&
    doc.status !== 'failed' &&
    doc.status !== 'canceled'
  );
}

/** Read the batch's files from the first one until ``want`` are covered. */
async function readFromStart(batchId: string, want: number) {
  const documents: BatchDocument[] = [];
  for (;;) {
    const page = await getBatchDocuments(batchId, documents.length);
    documents.push(...page.documents);
    const done =
      page.documents.length < page.limit ||
      documents.length >= page.summary.total ||
      documents.length >= want;
    if (done) {
      return {
        batch_id: page.batch_id,
        created_at: page.created_at,
        documents,
        summary: page.summary,
      };
    }
  }
}

/**
 * The files of one upload batch (US-114), a page at a time.
 *
 * The files on screen are re-read every few seconds while the batch can
 * still change: while any file is queued or processing, and while more
 * files of the same upload run can still join it. Whether it can is decided
 * from the server's batch-wide summary, so it is right even when the file
 * still running is not among those read. A failed read keeps the last list
 * on screen and retries shortly.
 *
 * ``gone`` is set when the server does not know the batch (it answers 404
 * for an unknown id and for someone else's) and for an id that could not be
 * one, which is never asked about. Results belong to the session they were
 * read for and are dropped if another account signs in.
 */
export function useBatchDocuments(batchId: string) {
  const session = useSessionToken();
  const valid = UUID.test(batchId);
  const key = `${session ?? ''}:${batchId}`;
  const [loaded, setLoaded] = useState<Loaded>(NOTHING);
  // Results for another batch or session are stale; show a clean slate.
  const state = loaded.forKey === key ? loaded : NOTHING;
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState<string | null>(null);
  // Bumped to read the files again from the start, after more were added.
  const [reloads, setReloads] = useState(0);

  const shownCount = useRef(0);
  const keyRef = useRef(key);
  useEffect(() => {
    shownCount.current = state.batch?.documents.length ?? 0;
    keyRef.current = key;
  });

  useEffect(() => {
    if (!valid) return;
    let current = true;
    let timer: ReturnType<typeof setTimeout> | undefined;

    async function load() {
      try {
        const want = Math.max(BATCH_FILES_PAGE_SIZE, shownCount.current);
        const latest = await readFromStart(batchId, want);
        if (!current) return;
        if (shownCount.current > want) {
          // More files were added to the screen while this was being read;
          // applying it would take them away again. Read for all of them.
          load();
          return;
        }
        setLoaded({ forKey: key, batch: latest, error: null, gone: false });
        // The summary and the rows are read separately, so a file can
        // change in between. Keep going while either says so.
        if (isBatchOpen(latest.summary) || latest.documents.some(isWaiting)) {
          timer = setTimeout(load, BATCH_POLL_INTERVAL_MS);
        }
      } catch (err) {
        if (!current) return;
        const apiError = toApiError(err);
        // 422: the server could not read the id as one. Asking again would
        // only get the same answer.
        if (apiError.status === 404 || apiError.status === 422) {
          setLoaded({ forKey: key, batch: null, error: null, gone: true });
          return;
        }
        setLoaded((previous) => ({
          forKey: key,
          // Keep the last list of this batch on screen while retrying.
          batch: previous.forKey === key ? previous.batch : null,
          error: apiError.message,
          gone: false,
        }));
        timer = setTimeout(load, BATCH_RETRY_INTERVAL_MS);
      }
    }

    load();
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [batchId, key, valid, reloads]);

  const shown = state.batch?.documents.length ?? 0;
  const hasMore = state.batch !== null && shown < state.batch.summary.total;

  const loadMore = useCallback(async () => {
    const startedFor = key;
    setLoadingMore(true);
    setMoreError(null);
    try {
      const page = await getBatchDocuments(batchId, shownCount.current);
      if (keyRef.current !== startedFor) return;
      setLoaded((previous) => {
        if (previous.forKey !== startedFor || !previous.batch) return previous;
        const seen = new Set(previous.batch.documents.map((doc) => doc.id));
        return {
          ...previous,
          batch: {
            ...previous.batch,
            documents: [
              ...previous.batch.documents,
              ...page.documents.filter((doc) => !seen.has(doc.id)),
            ],
            summary: page.summary,
          },
        };
      });
      // The files already on screen may have changed since they were read
      // (one deleted, one reprocessed). Read them all again from the start,
      // which also restarts the refresh if anything is running.
      setReloads((count) => count + 1);
    } catch (err) {
      if (keyRef.current === startedFor) {
        setMoreError(toApiError(err).message);
      }
    } finally {
      setLoadingMore(false);
    }
  }, [batchId, key]);

  return {
    batch: state.batch,
    error: state.error,
    gone: state.gone || !valid,
    hasMore,
    loadMore,
    loadingMore,
    moreError,
  };
}
