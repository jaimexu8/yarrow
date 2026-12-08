'use client';

import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { rotateDocumentPage, type DocumentSummary } from '@/lib/documents';
import { toApiError } from '@/lib/errors';
import { mergePageStates, type PageState } from '@/lib/pageStatus';
import type { DocumentProgress } from '@/lib/progress';
import type { DocumentTree } from '@/lib/viewer';

export type ViewMode = 'original' | 'split' | 'extracted';

export const MIN_ZOOM = 0.5;
export const MAX_ZOOM = 3.0;
export const ZOOM_STEP = 0.25;
export const DEFAULT_ZOOM = 1.0;

// Margin left alone on top of a page when navigating to it
const PAGE_SCROLL_MARGIN = 16;

export const THUMBNAILS_OPEN_STORAGE_KEY = 'yarrow.viewer.thumbnailsOpen';
const THUMBNAILS_DEFAULT_OPEN_QUERY = '(min-width: 1024px)';

function initialThumbnailsOpen(): boolean {
  try {
    const stored = window.localStorage.getItem(THUMBNAILS_OPEN_STORAGE_KEY);
    if (stored === 'true' || stored === 'false') return stored === 'true';
  } catch {}
  return window.matchMedia?.(THUMBNAILS_DEFAULT_OPEN_QUERY).matches ?? false;
}

function storeThumbnailsOpen(open: boolean) {
  try {
    window.localStorage.setItem(THUMBNAILS_OPEN_STORAGE_KEY, String(open));
  } catch {}
}
export type Pane = 'original' | 'extracted';

type ViewerState = {
  document: DocumentSummary;

  // Null until the parsed content has loaded. Corrections made in the
  // session are applied here before a full reload
  tree: DocumentTree | null;

  // Whether the viewer may correct text or edit tables (owner or reviewer).
  canEdit: boolean;

  pageStates: Map<number, PageState>;

  // Page count in the document, once known from either the file or the tree.
  pageCount: number | null;
  setPageCount: (count: number) => void;
  mode: ViewMode;
  setMode: (mode: ViewMode) => void;

  // The page the reader is on, from whichever pane they last scrolled.
  currentPage: number;

  // The page the viewer opened at from a ?page= link
  initialPage: number;

  // Bring a page to the top of every visible pane.
  scrollToPage: (page: number, pane?: Pane) => void;

  // Panes call these to make their pages reachable by scrollToPage.
  registerPage: (pane: Pane, page: number, element: HTMLElement | null) => void;
  // Returns true only when the page differs from the one already current.
  reportVisiblePage: (page: number) => boolean;

  highlightRegionId: string | null;
  highlightQuery: string;
  highlightCellId: string | null;
  setHighlightCellId: (cellId: string | null) => void;
  setHighlight: (
    regionId: string | null,
    query: string,
    cellId?: string | null
  ) => void;

  // Pages the reader has switched back to the raw original in the original
  // pane. A rotated page (image_key set) shows its corrected upright image by
  // default; selecting its page adds it here so the un-rotated original is
  // shown instead, for comparison.
  originalPages: Set<number>;
  toggleOriginalPage: (page: number) => void;

  // The manual clockwise rotation (0/90/180/270) the reader has applied to
  // each page in the original pane, keyed by page number. View-only: it turns
  // the displayed page around in place so a scan the auto-correction missed
  // can be read, without touching the stored image or re-running OCR.
  pageRotations: Record<number, number>;
  rotatePage: (page: number) => void;

  // Persist a page's rotation: re-run OCR on the page at (its current
  // server-side orientation plus the on-screen rotation), replace the stored
  // results, and clear the on-screen rotation. Returns the server error
  // message, or null on success.
  savePageRotation: (page: number) => Promise<string | null>;

  // Clear a page's manual rotation: re-run OCR with auto-detection deciding
  // the orientation again. Returns the server error message, or null.
  resetPageRotation: (page: number) => Promise<string | null>;

  // Track which region is currently active (hovered or clicked)
  activeRegionId: string | null;
  setActiveRegionId: (id: string | null) => void;

  showBoundingBoxes: boolean;
  setShowBoundingBoxes: (show: boolean) => void;

  // Repeated headers/footers/page numbers; off by default (US-88)
  showArtifacts: boolean;
  setShowArtifacts: (show: boolean) => void;

  zoom: number;
  setZoom: (zoom: number | ((prev: number) => number)) => void;
  zoomIn: () => void;
  zoomOut: () => void;
  resetZoom: () => void;

  thumbnailsOpen: boolean;
  setThumbnailsOpen: (open: boolean) => void;
  toggleThumbnails: () => void;

  shortcutsHelpOpen: boolean;
  setShortcutsHelpOpen: (open: boolean) => void;

  showLowConfidence: boolean;
  setShowLowConfidence: (show: boolean) => void;

  regionFilter: string | null;
  setRegionFilter: (filter: string | null) => void;

  /**
   * Record a saved correction in the loaded tree: the active text becomes
   * `text` and the region is flagged with its preserved OCR output, until a
   * full refresh replaces the tree.
   */
  applyRegionCorrection: (regionId: string, text: string) => void;
  /** Record an undone correction in the loaded tree. */
  undoRegionCorrection: (regionId: string) => void;
  /** Load the document again, e.g. after merging or splitting its tables. */
  refresh: () => void;
};

/*
 * Shared state for everything inside the viewer
 */
const ViewerContext = createContext<ViewerState | null>(null);

export function ViewerProvider({
  document,
  tree,
  progress = null,
  initialMode = 'split',
  initialPage = 1,
  initialZoom = DEFAULT_ZOOM,
  refresh,
  highlightRegionId: initialHighlightRegionId = null,
  highlightQuery: initialHighlightQuery = '',
  highlightCellId: initialHighlightCellId = null,
  children,
}: {
  document: DocumentSummary;
  tree: DocumentTree | null;
  progress?: DocumentProgress | null;
  initialMode?: ViewMode;
  initialPage?: number;
  initialZoom?: number;
  refresh: () => void;
  highlightRegionId?: string | null;
  highlightQuery?: string;
  highlightCellId?: string | null;
  children: ReactNode;
}) {
  const [mode, setMode] = useState<ViewMode>(initialMode);
  const [pageCount, setPageCount] = useState<number | null>(
    document.page_count
  );
  const [currentPage, setCurrentPage] = useState(initialPage);
  const [highlightRegionId, setHighlightRegionId] = useState<string | null>(
    initialHighlightRegionId
  );
  const [highlightQuery, setHighlightQuery] = useState(initialHighlightQuery);
  const [highlightCellId, setHighlightCellId] = useState<string | null>(
    initialHighlightCellId
  );
  const [activeRegionId, setActiveRegionId] = useState<string | null>(null);
  const [showBoundingBoxes, setShowBoundingBoxes] = useState(true);
  const [showArtifacts, setShowArtifacts] = useState(false);
  const [zoom, setZoom] = useState(initialZoom);

  const zoomIn = useCallback(() => {
    setZoom((current) =>
      Math.min(MAX_ZOOM, Math.round((current + ZOOM_STEP) * 100) / 100)
    );
  }, []);

  const zoomOut = useCallback(() => {
    setZoom((current) =>
      Math.max(MIN_ZOOM, Math.round((current - ZOOM_STEP) * 100) / 100)
    );
  }, []);

  const resetZoom = useCallback(() => {
    setZoom(DEFAULT_ZOOM);
  }, []);

  const [thumbnailsOpen, setThumbnailsOpenState] = useState(
    initialThumbnailsOpen
  );

  const setThumbnailsOpen = useCallback((open: boolean) => {
    setThumbnailsOpenState(open);
    storeThumbnailsOpen(open);
  }, []);

  const toggleThumbnails = useCallback(() => {
    setThumbnailsOpenState((open) => {
      storeThumbnailsOpen(!open);
      return !open;
    });
  }, []);
  const [shortcutsHelpOpen, setShortcutsHelpOpen] = useState(false);
  const [showLowConfidence, setShowLowConfidence] = useState(false);
  const [regionFilter, setRegionFilter] = useState<string | null>(null);
  const [originalPages, setOriginalPages] = useState<Set<number>>(new Set());
  const [pageRotations, setPageRotations] = useState<Record<number, number>>(
    {}
  );

  const toggleOriginalPage = useCallback((page: number) => {
    setOriginalPages((current) => {
      const next = new Set(current);
      if (next.has(page)) next.delete(page);
      else next.add(page);
      return next;
    });
  }, []);

  // Corrections save through the API and then land here, so find-in-document
  // and the rendered text reflect them without waiting for a full reload.
  // The prop wins again whenever the page passes a new tree in (reset
  // during render, the React-endorsed way to adjust state to props).
  const [treeWithCorrections, setTreeWithCorrections] = useState(tree);
  const [lastLoadedTree, setLastLoadedTree] = useState(tree);
  if (tree !== lastLoadedTree) {
    setLastLoadedTree(tree);
    setTreeWithCorrections(tree);
  }

  const rotatePage = useCallback((page: number) => {
    setPageRotations((current) => ({
      ...current,
      [page]: ((current[page] ?? 0) + 90) % 360,
    }));
  }, []);

  // The absolute rotation to save for a page: its stored orientation (the
  // manual override, else the auto-correction angle from its warning, else
  // upright) plus the on-screen rotation the reader applied.
  const savePageRotation = useCallback(
    async (page: number): Promise<string | null> => {
      const onScreen = pageRotations[page] ?? 0;
      if (onScreen === 0) return null;
      const node = treeWithCorrections?.pages.find(
        (candidate) => candidate.page_number === page
      );
      const auto = node?.warnings
        .map((warning) =>
          warning.message?.match(/auto-rotated by (-?\d+(?:\.\d+)?)°/)
        )
        .find((match) => match !== undefined);
      const base =
        node?.manual_rotation_deg ??
        (auto ? ((Number(auto[1]) % 360) + 360) % 360 : 0);
      const absolute = (((base + onScreen) % 360) + 360) % 360;
      try {
        await rotateDocumentPage(document.id, page, absolute);
        setPageRotations((current) => {
          const next = { ...current };
          delete next[page];
          return next;
        });
        refresh();
        return null;
      } catch (err) {
        return toApiError(err).message;
      }
    },
    [pageRotations, treeWithCorrections, document.id, refresh]
  );

  const resetPageRotation = useCallback(
    async (page: number): Promise<string | null> => {
      try {
        await rotateDocumentPage(document.id, page, null);
        refresh();
        return null;
      } catch (err) {
        return toApiError(err).message;
      }
    },
    [document.id, refresh]
  );

  const applyRegionCorrection = useCallback(
    (regionId: string, text: string) => {
      setTreeWithCorrections((current) => {
        if (!current) return current;
        const pages = current.pages.map((page) => ({
          ...page,
          regions: page.regions.map((region) =>
            region.id === regionId
              ? {
                  ...region,
                  text,
                  is_edited: true,
                  // The first correction freezes the OCR output as the
                  // diff's baseline; later corrections keep it.
                  original_text: region.is_edited
                    ? (region.original_text ?? null)
                    : (region.text ?? ''),
                }
              : region
          ),
        }));
        return { ...current, pages };
      });
    },
    []
  );

  const undoRegionCorrection = useCallback((regionId: string) => {
    setTreeWithCorrections((current) => {
      if (!current) return current;
      const pages = current.pages.map((page) => ({
        ...page,
        regions: page.regions.map((region) =>
          region.id === regionId
            ? {
                ...region,
                text: region.original_text ?? region.text,
                is_edited: false,
                original_text: null,
              }
            : region
        ),
      }));
      return { ...current, pages };
    });
  }, []);

  const setHighlight = useCallback(
    (regionId: string | null, query: string, cellId: string | null = null) => {
      setHighlightRegionId(regionId);
      setHighlightQuery(query);
      setHighlightCellId(cellId);
    },
    []
  );

  // Read synchronously by scroll handlers, which can fire before a re-render
  const currentPageRef = useRef(initialPage);

  const anchors = useRef<Record<Pane, Map<number, HTMLElement>>>({
    original: new Map(),
    extracted: new Map(),
  });

  const registerPage = useCallback(
    (pane: Pane, page: number, element: HTMLElement | null) => {
      if (element) anchors.current[pane].set(page, element);
      else anchors.current[pane].delete(page);
    },
    []
  );

  const scrollToPage = useCallback((page: number, pane?: Pane) => {
    currentPageRef.current = page;
    setCurrentPage(page);
    for (const p of ['original', 'extracted'] as const) {
      if (pane && pane !== p) continue;
      const element = anchors.current[p].get(page);
      const container = element?.closest<HTMLElement>('[data-viewer-scroll]');

      // If a pane is hidden, continue
      if (!element?.offsetParent || !container) continue;

      container.scrollTop +=
        element.getBoundingClientRect().top -
        container.getBoundingClientRect().top -
        PAGE_SCROLL_MARGIN;
    }
  }, []);

  const reportVisiblePage = useCallback((page: number) => {
    if (page === currentPageRef.current) return false;
    currentPageRef.current = page;
    setCurrentPage(page);
    return true;
  }, []);

  const pageStates = useMemo(
    () => mergePageStates(treeWithCorrections?.pages ?? [], progress),
    [treeWithCorrections, progress]
  );

  const value = useMemo<ViewerState>(
    () => ({
      document,
      tree: treeWithCorrections,
      canEdit: treeWithCorrections?.can_edit ?? false,
      pageStates,
      pageCount: pageCount ?? treeWithCorrections?.stats.page_count ?? null,
      setPageCount,
      mode,
      setMode,
      currentPage,
      initialPage,
      scrollToPage,
      registerPage,
      reportVisiblePage,
      highlightRegionId,
      highlightQuery,
      highlightCellId,
      setHighlightCellId,
      setHighlight,
      activeRegionId,
      setActiveRegionId,
      showBoundingBoxes,
      setShowBoundingBoxes,
      showArtifacts,
      setShowArtifacts,
      zoom,
      setZoom,
      zoomIn,
      zoomOut,
      resetZoom,
      thumbnailsOpen,
      setThumbnailsOpen,
      toggleThumbnails,
      shortcutsHelpOpen,
      setShortcutsHelpOpen,
      showLowConfidence,
      setShowLowConfidence,
      regionFilter,
      setRegionFilter,
      originalPages,
      toggleOriginalPage,
      pageRotations,
      rotatePage,
      savePageRotation,
      resetPageRotation,
      applyRegionCorrection,
      undoRegionCorrection,
      refresh,
    }),
    [
      document,
      treeWithCorrections,
      pageStates,
      pageCount,
      mode,
      currentPage,
      initialPage,
      scrollToPage,
      registerPage,
      refresh,
      reportVisiblePage,
      highlightRegionId,
      highlightQuery,
      highlightCellId,
      setHighlightCellId,
      setHighlight,
      activeRegionId,
      showBoundingBoxes,
      showArtifacts,
      zoom,
      zoomIn,
      zoomOut,
      resetZoom,
      thumbnailsOpen,
      setThumbnailsOpen,
      toggleThumbnails,
      shortcutsHelpOpen,
      showLowConfidence,
      regionFilter,
      originalPages,
      toggleOriginalPage,
      pageRotations,
      rotatePage,
      savePageRotation,
      resetPageRotation,
      applyRegionCorrection,
      undoRegionCorrection,
    ]
  );

  return (
    <ViewerContext.Provider value={value}>{children}</ViewerContext.Provider>
  );
}

export function useViewer(): ViewerState {
  const context = useContext(ViewerContext);
  if (!context)
    throw new Error('useViewer must be used within a ViewerProvider');
  return context;
}

/**
 * Keeps currentPage in step with a scrolling pane. The page whose top edge
 * most recently passed the upper third of the pane is the current one.
 * Returns an onScroll handler for the pane's scroll container.
 */
export function usePageTracking(pane: Pane) {
  const { reportVisiblePage, scrollToPage } = useViewer();
  return useCallback(
    (event: React.UIEvent<HTMLElement>) => {
      const container = event.currentTarget;

      // Hiding a pane resets its scroll and fires this with every page at
      // the top, which would read as the last page
      if (!container.offsetParent) return;

      const line =
        container.getBoundingClientRect().top + container.clientHeight / 3;
      let page: number | null = null;
      for (const element of Array.from(
        container.querySelectorAll<HTMLElement>(
          `[data-viewer-page][data-pane="${pane}"]`
        )
      )) {
        if (element.getBoundingClientRect().top <= line) {
          page = Number(element.dataset.viewerPage);
        } else {
          break;
        }
      }
      if (page !== null && reportVisiblePage(page)) {
        scrollToPage(page, pane === 'original' ? 'extracted' : 'original');
      }
    },
    [pane, reportVisiblePage, scrollToPage]
  );
}
