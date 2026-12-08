'use client';

import { useEffect, useId, useRef, useState } from 'react';
import { ChevronDown, ChevronUp, Search, X } from 'lucide-react';
import {
  findInDocument,
  sameDocumentHit,
  type DocumentHit,
} from '@/lib/documentSearch';
import { cn } from '@/lib/cn';
import { useViewer } from './ViewerContext';

const ICON_BUTTON =
  'rounded-md p-1.5 text-slate-600 hover:bg-slate-100 hover:text-slate-900 disabled:cursor-not-allowed disabled:text-slate-300 disabled:hover:bg-transparent focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-900';

function showExtracted(
  setMode: (mode: 'original' | 'split' | 'extracted') => void
) {
  setMode(
    window.matchMedia('(min-width: 768px)').matches ? 'split' : 'extracted'
  );
}

export function FindInDocument() {
  const {
    document,
    tree,
    mode,
    highlightRegionId,
    highlightQuery,
    highlightCellId,
    setHighlight,
    setMode,
  } = useViewer();
  const inputId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const highlightRef = useRef({
    regionId: highlightRegionId,
    cellId: highlightCellId,
  });
  const modeRef = useRef(mode);
  const hitsRef = useRef<DocumentHit[]>([]);
  const draftRef = useRef(highlightQuery);
  const [draft, setDraft] = useState(highlightQuery);
  const [hits, setHits] = useState<DocumentHit[]>([]);
  const [active, setActive] = useState(0);

  useEffect(() => {
    highlightRef.current = {
      regionId: highlightRegionId,
      cellId: highlightCellId,
    };
  }, [highlightRegionId, highlightCellId]);

  useEffect(() => {
    modeRef.current = mode;
  }, [mode]);

  useEffect(() => {
    hitsRef.current = hits;
  }, [hits]);

  useEffect(() => {
    if (!tree) return;
    const term = draft.trim();
    const draftChanged = draftRef.current !== draft;
    draftRef.current = draft;

    if (!term) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- Clearing find state must stay atomic with an empty draft.
      setHits([]);
      hitsRef.current = [];
      if (draftChanged) {
        setHighlight(null, '');
      }
      setActive(0);
      return;
    }

    if (draftChanged) {
      setHits([]);
      hitsRef.current = [];
      setActive(0);
    }

    let cancelled = false;
    findInDocument(document.id, term)
      .then((nextHits) => {
        if (cancelled) return;
        hitsRef.current = nextHits;
        setHits(nextHits);

        if (nextHits.length === 0) {
          // Keep the current page. Only clear a prior find highlight when the
          // query itself changed; leave URL/deep-link highlights alone.
          if (draftChanged) {
            setHighlight(null, term);
          }
          setActive(0);
          return;
        }

        if (!draftChanged) {
          const keep = nextHits.findIndex((hit) =>
            sameDocumentHit(hit, {
              regionId: highlightRef.current.regionId ?? '',
              cellId: highlightRef.current.cellId,
            })
          );
          setActive(keep >= 0 ? keep : 0);
          return;
        }

        setActive(0);
        const first = nextHits[0];
        setHighlight(first.regionId, term, first.cellId ?? null);
        if (modeRef.current === 'original') {
          showExtracted(setMode);
        }
      })
      .catch(() => {
        if (cancelled) return;
        hitsRef.current = [];
        setHits([]);
        setActive(0);
      });

    return () => {
      cancelled = true;
    };
  }, [document.id, tree, draft, setHighlight, setMode]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'f') {
        event.preventDefault();
        inputRef.current?.focus();
        inputRef.current?.select();
      }
    }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  function go(delta: number) {
    const list = hitsRef.current;
    if (list.length === 0) return;

    const current = list.findIndex((hit) =>
      sameDocumentHit(hit, {
        regionId: highlightRef.current.regionId ?? '',
        cellId: highlightRef.current.cellId,
      })
    );
    const base = current >= 0 ? current : active;
    const index = (base + delta + list.length) % list.length;
    const hit = list[index];
    setActive(index);
    setHighlight(hit.regionId, draft.trim(), hit.cellId ?? null);
    if (modeRef.current === 'original') showExtracted(setMode);
  }

  function clear() {
    setDraft('');
    inputRef.current?.focus();
  }

  const term = draft.trim();
  const label =
    !term || !tree
      ? ''
      : hits.length === 0
        ? 'No matches'
        : `${active + 1} of ${hits.length}`;

  return (
    <div className="flex min-w-0 items-center gap-1">
      <label htmlFor={inputId} className="sr-only">
        Find in this document
      </label>
      <div className="relative min-w-0">
        <Search
          aria-hidden="true"
          className="pointer-events-none absolute left-2 top-1/2 size-3.5 -translate-y-1/2 text-slate-400"
        />
        <input
          ref={inputRef}
          id={inputId}
          type="text"
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter') {
              event.preventDefault();
              go(event.shiftKey ? -1 : 1);
            }
            if (event.key === 'Escape') {
              event.preventDefault();
              clear();
            }
          }}
          placeholder="Find in document"
          autoComplete="off"
          className="w-40 rounded-md border-slate-300 py-1.5 pl-7 pr-7 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:ring-slate-900 sm:w-52"
        />
        {draft && (
          <button
            type="button"
            className={cn(
              ICON_BUTTON,
              'absolute right-0.5 top-1/2 -translate-y-1/2'
            )}
            onClick={clear}
          >
            <X aria-hidden="true" className="size-3.5" />
            <span className="sr-only">Clear find</span>
          </button>
        )}
      </div>
      <p
        aria-live="polite"
        className="hidden min-w-[4.5rem] text-xs tabular-nums text-slate-500 sm:block"
      >
        {label}
      </p>
      <button
        type="button"
        className={ICON_BUTTON}
        disabled={hits.length === 0}
        onClick={() => go(-1)}
      >
        <ChevronUp aria-hidden="true" className="size-4" />
        <span className="sr-only">Previous match</span>
      </button>
      <button
        type="button"
        className={ICON_BUTTON}
        disabled={hits.length === 0}
        onClick={() => go(1)}
      >
        <ChevronDown aria-hidden="true" className="size-4" />
        <span className="sr-only">Next match</span>
      </button>
    </div>
  );
}
