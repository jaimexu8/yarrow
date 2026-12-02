'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import {
  BATCH_PAGE_SIZE,
  isBatchOpen,
  listBatches,
  type BatchSummary,
} from './documents';
import { toApiError } from './errors';
import { BATCH_POLL_INTERVAL_MS } from './useBatchDocuments';
import { useSessionToken } from './useSessionToken';

/** The most batches the server returns in one request. */
const MAX_PAGE_SIZE = 100;

type Loaded = {
  /** The session these rows were read for; another session starts empty. */
  forSession: string | null;
  batches: BatchSummary[] | null;
  total: number;
  /** Where the next older page starts; null when nothing older is left. */
  nextCursor: string | null;
  error: string | null;
};

function nothing(session: string | null): Loaded {
  return {
    forSession: session,
    batches: null,
    total: 0,
    nextCursor: null,
    error: null,
  };
}

/** Read from the newest batch down until ``want`` rows are covered. */
async function readFromTop(want: number) {
  const batches: BatchSummary[] = [];
  let cursor: string | null = null;
  let total = 0;
  do {
    const page = await listBatches({
      before: cursor ?? undefined,
      limit: Math.min(
        MAX_PAGE_SIZE,
        Math.max(BATCH_PAGE_SIZE, want - batches.length)
      ),
    });
    batches.push(...page.batches);
    total = page.total;
    cursor = page.next_cursor;
  } while (cursor !== null && batches.length < want);
  return { batches, total, cursor };
}

/**
 * The signed-in user's upload batches (US-114), newest first.
 *
 * - While any listed batch is still running, the whole list on screen is
 *   read again every few seconds and replaced in one go, however many pages
 *   were loaded, so every row stays current and a batch that is gone leaves.
 * - Older pages continue from the server's cursor, so a batch added or
 *   removed in the meantime can neither hide one nor repeat one.
 * - Rows belong to the session they were read for. If another tab signs in
 *   as someone else, they are dropped and late answers are ignored.
 */
export function useBatchHistory() {
  const session = useSessionToken();
  const [loaded, setLoaded] = useState<Loaded>(() => nothing(session));
  const state = loaded.forSession === session ? loaded : nothing(session);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState<string | null>(null);
  // Bumped to read the list again: by "Try again" and by the refresh below.
  const [reloads, setReloads] = useState(0);

  const shownCount = useRef(0);
  const sessionRef = useRef(session);
  useEffect(() => {
    shownCount.current = state.batches?.length ?? 0;
    sessionRef.current = session;
  });

  useEffect(() => {
    let current = true;
    const want = shownCount.current;
    readFromTop(want)
      .then(({ batches, total, cursor }) => {
        if (!current) return;
        if (shownCount.current > want) {
          // Older uploads were added to the screen while this was being
          // read. It covers fewer rows than are shown now, so applying it
          // would take them away again: read once more for all of them.
          setReloads((count) => count + 1);
          return;
        }
        setLoaded({
          forSession: session,
          batches,
          total,
          nextCursor: cursor,
          error: null,
        });
      })
      .catch((err) => {
        if (!current) return;
        const message = toApiError(err).message;
        setLoaded((previous) => ({
          ...(previous.forSession === session ? previous : nothing(session)),
          error: message,
        }));
      });
    return () => {
      current = false;
    };
  }, [reloads, session]);

  // While any listed batch can still change, read the list again every few
  // seconds; stop once they are all over. A failed read stops it too, until
  // "Try again".
  const open = state.batches?.some(isBatchOpen) ?? false;
  useEffect(() => {
    if (!open || state.error) return;
    const timer = setTimeout(
      () => setReloads((count) => count + 1),
      BATCH_POLL_INTERVAL_MS
    );
    return () => clearTimeout(timer);
  }, [open, state.batches, state.error]);

  const retry = useCallback(() => {
    setLoaded((previous) => ({ ...previous, error: null }));
    setReloads((count) => count + 1);
  }, []);

  const loadMore = useCallback(async () => {
    const cursor = state.nextCursor;
    if (cursor === null) return;
    const startedFor = session;
    setLoadingMore(true);
    setMoreError(null);
    try {
      const page = await listBatches({ before: cursor });
      // Another account signed in meanwhile: these rows are not theirs.
      if (sessionRef.current !== startedFor) return;
      setLoaded((previous) => {
        if (previous.forSession !== startedFor) return previous;
        const shown = previous.batches ?? [];
        const seen = new Set(shown.map((batch) => batch.batch_id));
        return {
          ...previous,
          batches: [
            ...shown,
            ...page.batches.filter((batch) => !seen.has(batch.batch_id)),
          ],
          total: page.total,
          nextCursor: page.next_cursor,
        };
      });
      // What was already on screen may have changed since it was read (a
      // batch gone, a new one on top). Read it all again so the rows, the
      // count and the cursor agree.
      setReloads((count) => count + 1);
    } catch (err) {
      if (sessionRef.current === startedFor) {
        setMoreError(toApiError(err).message);
      }
    } finally {
      setLoadingMore(false);
    }
  }, [session, state.nextCursor]);

  return {
    batches: state.batches,
    total: state.total,
    hasMore: state.nextCursor !== null,
    error: state.error,
    retry,
    loadMore,
    loadingMore,
    moreError,
  };
}
