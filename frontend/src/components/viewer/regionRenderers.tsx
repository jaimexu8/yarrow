import {
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type MouseEvent,
  type ReactNode,
} from 'react';
import { ImageIcon, Pencil, Undo2 } from 'lucide-react';
import { HighlightedText } from '@/lib/highlight';
import { correctionErrorDetail } from '@/lib/corrections';
import { undoRegionCorrection as undoCorrectionApi } from '@/lib/corrections';
import {
  getRegionImage,
  type RegionNode,
  type TableCellNode,
  type TableNode,
} from '@/lib/viewer';
import { scrollElementInViewerPane } from '@/lib/viewerScroll';
import { useViewer } from './ViewerContext';
import { InlineRegionEditor } from './InlineRegionEditor';
import { CorrectionDiffModal } from './CorrectionDiffModal';
import { cn } from '@/lib/cn';

/*
 * How each region of the parsed tree is shown in the extracted pane. The
 * rules mirror backend/app/services/markdown.py, so the viewer renders
 * like markdown.
 */

const HEADING_LEVELS: Record<string, 1 | 2 | 3> = {
  doc_title: 1,
  title: 1,
  paragraph_title: 2,
  section_title: 2,
  sub_paragraph_title: 3,
};
const TABLE_LABELS = new Set(['table']);
const TABLE_CAPTION_LABELS = new Set(['table_title', 'table_caption']);
const FIGURE_LABELS = new Set(['image', 'figure', 'chart', 'seal']);
const FORMULA_LABELS = new Set(['formula', 'equation']);
const ARTIFACT_LABELS = new Set(['footer', 'number', 'page_number']);

export type RegionKind =
  | 'heading'
  | 'paragraph'
  | 'table'
  | 'caption'
  | 'figure'
  | 'formula'
  | 'artifact';

export function isPageArtifact(region: RegionNode): boolean {
  if (region.is_artifact) return true;
  return ARTIFACT_LABELS.has(region.region_type ?? '');
}

export function regionKind(region: RegionNode): RegionKind {
  const label = region.region_type ?? '';
  if (TABLE_LABELS.has(label)) return 'table';
  if (TABLE_CAPTION_LABELS.has(label)) return 'caption';
  if (FIGURE_LABELS.has(label)) return 'figure';
  if (FORMULA_LABELS.has(label)) return 'formula';
  if (isPageArtifact(region)) return 'artifact';
  if (label in HEADING_LEVELS || label === 'header') return 'heading';
  return 'paragraph';
}

export function isRegionFilterMatch(
  region: RegionNode,
  filter: string | null
): boolean {
  if (!filter || filter === 'all') return false;
  const kind = regionKind(region);
  const rawType = (region.region_type ?? '').toLowerCase();

  if (filter === 'header') {
    return (
      kind === 'heading' ||
      rawType === 'header' ||
      rawType in HEADING_LEVELS ||
      rawType.includes('title')
    );
  }
  if (filter === 'paragraph') {
    return (
      kind === 'paragraph' || rawType === 'paragraph' || rawType === 'text'
    );
  }
  if (filter === 'table') {
    return kind === 'table' || kind === 'caption' || rawType.includes('table');
  }
  if (filter === 'figure') {
    return kind === 'figure' || FIGURE_LABELS.has(rawType);
  }
  return false;
}

/** Collapse runs of spaces and tabs, keep line breaks. */
function clean(text: string | null): string {
  return (text ?? '')
    .replace(/\r\n?/g, '\n')
    .replace(/[ \t]+/g, ' ')
    .trim();
}

export type RegionRenderContext = {
  /** The logical table to show at this region, or null for a later part of
   * a table already shown where it started. */
  table: TableNode | null;
  /** The previous region was a table caption, so a table should not repeat
   * its stored title. */
  captioned: boolean;
  query?: string;
};

type RegionRenderer = (
  region: RegionNode,
  context: RegionRenderContext
) => ReactNode;

// Headings sit one level below the page's own <h1> (the filename).
const HEADING_TAGS = { 1: 'h2', 2: 'h3', 3: 'h4' } as const;

const BULLET = /^\s*[•▪◦·‣∙*\-–—]\s+/;
const ORDERED = /^\s*(\d{1,3})[.)]\s+/;

function mark(text: string, query?: string): ReactNode {
  return query ? <HighlightedText text={text} query={query} /> : text;
}

/**
 * Paragraphs and lists. The OCR has no list label, so bullet and numbered
 * lines inside a text region become lists, as in the export.
 */
function TextBlock({ text, query }: { text: string; query?: string }) {
  type Block =
    | { type: 'p'; lines: string[] }
    | { type: 'ul' | 'ol'; items: string[]; start?: number };
  const blocks: Block[] = [];

  for (const raw of text.split('\n')) {
    const line = raw.trim();
    const last = blocks[blocks.length - 1];
    if (!line) {
      blocks.push({ type: 'p', lines: [] });
      continue;
    }

    const ordered = ORDERED.exec(line);

    // If the line starts with a bullet or an ordered list marker, treat it as a list item.
    if (BULLET.test(line) || ordered) {
      // Determine the type of list (ordered or unordered) and the list item content.
      const type = ordered ? 'ol' : 'ul';
      const item = line.replace(ordered ? ORDERED : BULLET, '');

      // Add the list item to the current list or start a new list if necessary.
      if (last?.type === type) last.items.push(item);
      else
        blocks.push({
          type,
          items: [item],
          start: ordered ? Number(ordered[1]) : undefined,
        });
    } else if (last?.type === 'p') {
      // Append the current line to the last paragraph block.
      last.lines.push(line);
    } else {
      // Start a new paragraph block with the current line.
      blocks.push({ type: 'p', lines: [line] });
    }
  }

  return (
    <>
      {blocks.map((block, index) => {
        if (block.type === 'p') {
          return block.lines.length ? (
            <p key={index}>{mark(block.lines.join(' '), query)}</p>
          ) : null;
        }
        const List = block.type;
        return (
          <List key={index} start={block.start}>
            {block.items.map((item, itemIndex) => (
              <li key={itemIndex}>{mark(item, query)}</li>
            ))}
          </List>
        );
      })}
    </>
  );
}

/**
 * A logical table from its cells. Unlike the Markdown export, cells that
 * span rows or columns keep their spans. Leading rows made only of header
 * cells form the table head.
 */
function TableBlock({
  table,
  captioned,
  query,
}: {
  table: TableNode;
  captioned: boolean;
  query?: string;
}) {
  const {
    highlightCellId,
    highlightRegionId,
    setHighlightCellId,
    scrollToPage,
    mode,
    setMode,
  } = useViewer();
  const highlightedCell = useRef<HTMLTableCellElement | null>(null);
  const lastClickedCellId = useRef<string | null>(null);
  const highlightedCellNode =
    highlightCellId !== null
      ? (table.cells.find((cell) => cell.id === highlightCellId) ?? null)
      : null;
  const showsHighlightedCell = highlightedCellNode !== null;

  useEffect(() => {
    if (!showsHighlightedCell) return;
    if (lastClickedCellId.current === highlightCellId) {
      lastClickedCellId.current = null;
      return;
    }
    if (
      highlightRegionId === null &&
      highlightedCellNode &&
      highlightedCellNode.page_number !== table.first_page
    ) {
      return;
    }
    const timer = window.setTimeout(() => {
      if (highlightedCell.current) {
        scrollElementInViewerPane(highlightedCell.current, 'center');
      }
    }, 50);
    return () => window.clearTimeout(timer);
  }, [
    highlightCellId,
    highlightRegionId,
    highlightedCellNode,
    showsHighlightedCell,
    table.first_page,
  ]);

  function selectCell(
    event:
      MouseEvent<HTMLTableCellElement> | KeyboardEvent<HTMLTableCellElement>,
    cell: TableCellNode
  ) {
    event.stopPropagation();
    lastClickedCellId.current = cell.id;
    setHighlightCellId(cell.id);
    scrollToPage(cell.page_number, 'original');
    if (mode === 'extracted') {
      setMode(
        window.matchMedia?.('(min-width: 768px)').matches ? 'split' : 'original'
      );
    }
    if (cell.id === highlightCellId) {
      const selector = `[data-table-cell-id="${
        typeof CSS !== 'undefined' && typeof CSS.escape === 'function'
          ? CSS.escape(cell.id)
          : cell.id
      }"]`;
      const element = window.document.querySelector<HTMLElement>(selector);
      if (element) scrollElementInViewerPane(element, 'center');
    }
  }

  const rows = new Map<number, TableCellNode[]>();

  // Organize the table cells by their row number.
  for (const cell of table.cells) {
    rows.set(cell.row, [...(rows.get(cell.row) ?? []), cell]);
  }

  const rowNumbers = Array.from(
    { length: table.row_count },
    (_, index) => index
  );

  // Determine the number of header rows: consecutive rows at the top where all cells are headers.
  let headRows = 0;
  while (
    headRows < rowNumbers.length &&
    (rows.get(headRows) ?? []).length > 0 &&
    (rows.get(headRows) ?? []).every((cell) => cell.is_header)
  ) {
    headRows += 1;
  }

  // If no header rows are found but there are header cells, treat the first row as the header.
  if (headRows === 0 && !table.cells.some((cell) => cell.is_header)) {
    headRows = Math.min(1, rowNumbers.length);
  }

  const renderRow = (row: number, header: boolean) => (
    <tr key={row}>
      {(rows.get(row) ?? [])
        .sort((a, b) => a.col - b.col)
        .map((cell) => {
          const Cell = header || cell.is_header ? 'th' : 'td';
          const highlighted = cell.id === highlightCellId;
          return (
            <Cell
              key={cell.id}
              ref={highlighted ? highlightedCell : undefined}
              data-cell-id={cell.id}
              data-page-number={cell.page_number}
              tabIndex={0}
              aria-selected={highlighted}
              onClick={(event) => selectCell(event, cell)}
              onKeyDown={(event) => {
                if (event.key === 'Enter' || event.key === ' ') {
                  event.preventDefault();
                  selectCell(event, cell);
                }
              }}
              className={cn(
                'cursor-pointer transition-colors hover:bg-amber-50/60',
                Cell === 'th' && 'bg-slate-50',
                highlighted && 'ring-2 ring-amber-400 bg-amber-50 ring-inset'
              )}
              rowSpan={cell.row_span > 1 ? cell.row_span : undefined}
              colSpan={cell.col_span > 1 ? cell.col_span : undefined}
              scope={Cell === 'th' && header ? 'col' : undefined}
            >
              {mark(clean(cell.text), query)}
            </Cell>
          );
        })}
    </tr>
  );

  return (
    <figure className="not-prose my-5">
      {table.title && !captioned && (
        <figcaption className="mb-2 text-sm font-semibold text-slate-900">
          {mark(clean(table.title), query)}
        </figcaption>
      )}
      <div className="overflow-x-auto rounded-lg border border-slate-200">
        <table className="w-full border-collapse text-left text-sm text-slate-700 [&_td]:border-t [&_td]:border-slate-200 [&_td]:px-3 [&_td]:py-2 [&_td]:align-top [&_th]:px-3 [&_th]:py-2 [&_th]:font-semibold [&_th]:text-slate-900">
          {headRows > 0 && (
            <thead>
              {rowNumbers.slice(0, headRows).map((row) => renderRow(row, true))}
            </thead>
          )}
          <tbody>
            {rowNumbers.slice(headRows).map((row) => renderRow(row, false))}
          </tbody>
        </table>
      </div>
    </figure>
  );
}

/**
 * A figure's cropped picture, or a placeholder naming it when there is no
 * picture or it cannot be loaded.
 */
function FigureBlock({
  region,
  query,
}: {
  region: RegionNode;
  query?: string;
}) {
  const { document } = useViewer();
  const [image, setImage] = useState<
    { state: 'loading' } | { state: 'ready'; url: string } | { state: 'failed' }
  >({ state: 'loading' });

  useEffect(() => {
    if (!region.image_key) return;
    let url: string | null = null;
    let cancelled = false;

    getRegionImage(document.id, region.id)
      .then((blob) => {
        if (cancelled) return;
        url = URL.createObjectURL(blob);
        setImage({ state: 'ready', url });
      })
      .catch(() => {
        if (!cancelled) setImage({ state: 'failed' });
      });

    return () => {
      cancelled = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [document.id, region.id, region.image_key]);

  const label = (region.region_type ?? 'figure').replace(/_/g, ' ');
  const caption = region.caption ? mark(clean(region.caption), query) : null;

  if (!region.image_key || image.state === 'failed') {
    return (
      <div className="not-prose my-5 flex items-center gap-3 rounded-lg border border-dashed border-slate-300 bg-slate-50 px-4 py-3 text-sm text-slate-600">
        <ImageIcon
          aria-hidden="true"
          className="size-4 shrink-0 text-slate-400"
        />
        <span>
          <span className="capitalize">{label}</span>
          {caption ? <> — {caption}</> : null}
        </span>
      </div>
    );
  }

  const width = region.bbox.x1 - region.bbox.x0;
  const height = region.bbox.y1 - region.bbox.y0;

  return (
    <figure className="not-prose my-5">
      <div
        // Sized from the bbox before the picture arrives, so loading it does
        // not shift the pages below. Never scaled past its own size.
        style={{
          width: `min(100%, ${width}px)`,
          aspectRatio: `${width} / ${height}`,
        }}
        className="mx-auto overflow-hidden rounded-md bg-slate-100 ring-1 ring-slate-900/5"
      >
        {image.state === 'ready' && (
          // A blob URL, which next/image cannot optimize
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={image.url}
            alt={
              region.caption
                ? clean(region.caption)
                : `${label} on page ${region.page_number}`
            }
            className="size-full object-contain"
          />
        )}
      </div>
      {caption && (
        <figcaption className="mt-2 text-center text-sm text-slate-600">
          {caption}
        </figcaption>
      )}
    </figure>
  );
}

const RENDERERS: Record<RegionKind, RegionRenderer> = {
  heading: (region, { query }) => {
    const text = clean(region.text);
    if (!text) return null;
    const Tag = HEADING_TAGS[HEADING_LEVELS[region.region_type ?? ''] ?? 2];
    return <Tag>{mark(text, query)}</Tag>;
  },
  paragraph: (region, { query }) => {
    const text = clean(region.text);
    return text ? <TextBlock text={text} query={query} /> : null;
  },
  caption: (region, { query }) => {
    const text = clean(region.text);
    return text ? (
      <p>
        <strong>{mark(text, query)}</strong>
      </p>
    ) : null;
  },
  table: (_region, { table, captioned, query }) =>
    table ? (
      <TableBlock table={table} captioned={captioned} query={query} />
    ) : null,
  figure: (region, { query }) => <FigureBlock region={region} query={query} />,
  formula: (region, { query }) => {
    const text = clean(region.text);
    return text ? (
      <pre className="whitespace-pre-wrap">
        <code>{mark(text, query)}</code>
      </pre>
    ) : null;
  },
  // Running headers, footers and page numbers: kept, as in the viewer's
  // Markdown, but quiet so they do not read as content.
  artifact: (region, { query }) => {
    const text = clean(region.text);
    return text ? (
      <p className="not-prose my-2 text-xs text-slate-400">
        {mark(text, query)}
      </p>
    ) : null;
  },
};

/**
 * One region of the extracted document. The wrapper carries the region's id
 * and page so features such as highlighting or labeling can locate the block.
 */
export function RegionBlock({
  region,
  context,
}: {
  region: RegionNode;
  context: RegionRenderContext;
}) {
  const {
    document,
    highlightRegionId,
    highlightQuery,
    activeRegionId,
    setActiveRegionId,
    scrollToPage,
    regionFilter,
    undoRegionCorrection,
    refresh,
    canEdit,
  } = useViewer();
  const [editing, setEditing] = useState(false);
  const [showDiff, setShowDiff] = useState(false);
  const [undoing, setUndoing] = useState(false);
  const [undoError, setUndoError] = useState<string | null>(null);

  const revertCorrection = async () => {
    if (undoing) return;
    setUndoing(true);
    setUndoError(null);
    try {
      const result = await undoCorrectionApi(document.id, region.id);
      if (result.changed) undoRegionCorrection(region.id);
      refresh();
    } catch (caught) {
      setUndoError(
        correctionErrorDetail(caught) ?? 'Could not revert the correction.'
      );
    } finally {
      setUndoing(false);
    }
  };

  const kind = regionKind(region);
  const content = RENDERERS[kind](region, {
    ...context,
    query: highlightQuery,
  });
  if (!content) return null;

  const focused = region.id === highlightRegionId;
  const isActive = activeRegionId === region.id;
  const isFilterMatch = isRegionFilterMatch(region, regionFilter);
  const isFilterActive = Boolean(regionFilter && regionFilter !== 'all');
  const isDimmed = isFilterActive && !isFilterMatch;

  // Table text lives in its cells and figure regions have no text row, so
  // only the text-bearing kinds take the inline editor.
  // The backend refuses corrections on documents that are still processing,
  // so don't offer the editor until the document completed.
  const editable =
    canEdit &&
    kind !== 'table' &&
    region.text != null &&
    document.status === 'completed';
  const showEdited = region.is_edited === true;

  const stop = (event: MouseEvent) => event.stopPropagation();

  return (
    <div
      id={`region-${region.id}`}
      data-region-id={region.id}
      data-region-type={region.region_type ?? undefined}
      data-page={region.page_number}
      data-page-number={region.page_number}
      onClick={() => scrollToPage(region.page_number)}
      onMouseEnter={() => setActiveRegionId(region.id)}
      onMouseLeave={() => {
        if (activeRegionId === region.id) setActiveRegionId(null);
      }}
      className={cn(
        'group relative rounded-md border p-2 -mx-2 transition-all cursor-pointer',
        focused
          ? 'scroll-mt-8 border-transparent bg-amber-50 ring-2 ring-amber-400'
          : isActive
            ? 'border-blue-300 bg-blue-50'
            : isFilterMatch
              ? 'border-indigo-400 bg-indigo-50/80 ring-2 ring-indigo-400 shadow-sm'
              : 'border-transparent hover:border-slate-200 hover:bg-slate-50/50',
        isDimmed && !isActive && !focused && 'opacity-35 hover:opacity-100'
      )}
    >
      <div className="absolute right-2 top-2 flex items-center gap-2 opacity-60 group-hover:opacity-100 transition-opacity">
        {editable && (
          <button
            type="button"
            onClick={(event) => {
              stop(event);
              setEditing(true);
            }}
            aria-label={`Correct text on page ${region.page_number}`}
            title="Correct this text"
            className="rounded border border-slate-200 bg-white p-1 shadow-sm text-slate-500 hover:text-slate-900 hover:bg-slate-50"
          >
            <Pencil aria-hidden="true" className="size-3.5" />
          </button>
        )}
        {region.region_type && (
          <span
            className={cn(
              'rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider',
              isFilterMatch
                ? 'bg-indigo-600 text-white font-bold ring-1 ring-indigo-400'
                : 'bg-indigo-100 text-indigo-700'
            )}
          >
            {region.region_type}
          </span>
        )}
        {showEdited && (
          <button
            type="button"
            onClick={(event) => {
              stop(event);
              setShowDiff(true);
            }}
            aria-label={`View the correction on page ${region.page_number}`}
            title="This text was corrected; click to compare with the OCR output"
            className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-amber-800 ring-1 ring-amber-300"
          >
            edited
          </button>
        )}
        {showEdited && editable && (
          <button
            type="button"
            onClick={(event) => {
              stop(event);
              void revertCorrection();
            }}
            disabled={undoing}
            aria-label={`Revert this correction on page ${region.page_number}`}
            title="Revert this correction to the raw OCR output"
            className="flex items-center gap-1 rounded-md border border-amber-300 bg-amber-50 px-2 py-0.5 text-xs font-semibold text-amber-800 shadow-sm hover:bg-amber-100 disabled:opacity-60"
          >
            <Undo2 aria-hidden="true" className="size-3.5" />
            {undoing ? 'Reverting…' : 'Undo'}
          </button>
        )}
        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs font-medium text-slate-500 shadow-sm border border-slate-200">
          p. {region.page_number}
        </span>
      </div>
      {editing ? (
        <InlineRegionEditor
          documentId={document.id}
          regionId={region.id}
          initialText={region.text ?? ''}
          pageNumber={region.page_number}
          onDone={() => setEditing(false)}
        />
      ) : (
        content
      )}
      {undoError && (
        <p role="alert" className="mt-1 text-sm text-red-600">
          {undoError}
        </p>
      )}
      {showEdited && region.original_text != null && (
        <CorrectionDiffModal
          documentId={document.id}
          regionId={region.id}
          pageNumber={region.page_number}
          editedText={region.text ?? ''}
          originalText={region.original_text}
          canRevert={editable}
          open={showDiff}
          onClose={() => setShowDiff(false)}
        />
      )}
    </div>
  );
}
