import { useEffect, useMemo, useRef } from 'react';
import { useViewer } from './ViewerContext';
import type { PageOverlayInfo } from './PageView';
import { isPageArtifact, isRegionFilterMatch } from './regionRenderers';
import { cn } from '@/lib/cn';
import { isLowConfidence, type BBox } from '@/lib/viewer';
import { scrollElementInViewerPane } from '@/lib/viewerScroll';

function hasPositiveBBox(bbox: BBox | null | undefined): bbox is BBox {
  return Boolean(bbox && bbox.x1 > bbox.x0 && bbox.y1 > bbox.y0);
}

export function BoundingBoxCanvas({
  page,
  displayWidth,
  displayHeight,
}: PageOverlayInfo) {
  const {
    tree,
    activeRegionId,
    setActiveRegionId,
    highlightCellId,
    setHighlightCellId,
    regionFilter,
    showLowConfidence,
    showArtifacts,
  } = useViewer();
  const highlightedCellRef = useRef<HTMLDivElement | null>(null);

  const tableCells = useMemo(() => {
    if (!tree || !page) return [];
    return tree.tables.flatMap((table) => {
      const regionIdByPart = new Map(
        table.parts.map((part) => [part.region_table_id, part.region_id])
      );
      return table.cells
        .filter(
          (cell) =>
            cell.page_number === page.page_number && hasPositiveBBox(cell.bbox)
        )
        .map((cell) => ({
          cell,
          tableId: table.id,
          regionId: regionIdByPart.get(cell.region_table_id) ?? null,
        }));
    });
  }, [tree, page]);

  const hasHighlightedCell =
    highlightCellId !== null &&
    tableCells.some(({ cell }) => cell.id === highlightCellId);

  useEffect(() => {
    if (!hasHighlightedCell) return;
    if (highlightedCellRef.current) {
      scrollElementInViewerPane(highlightedCellRef.current, 'center');
    }
  }, [highlightCellId, hasHighlightedCell]);

  if (
    !page ||
    !page.width ||
    !page.height ||
    displayWidth <= 0 ||
    displayHeight <= 0
  )
    return null;

  const scaleX = displayWidth / page.width;
  const scaleY = displayHeight / page.height;

  return (
    <div className="absolute inset-0 z-10 overflow-hidden pointer-events-none">
      {page.regions.map((region) => {
        if (!region.bbox) return null;
        if (!showArtifacts && isPageArtifact(region)) return null;
        const [x0, y0, x1, y1] = [
          region.bbox.x0,
          region.bbox.y0,
          region.bbox.x1,
          region.bbox.y1,
        ];
        const scaledX0 = Math.round(x0 * scaleX);
        const scaledY0 = Math.round(y0 * scaleY);
        const scaledX1 = Math.round(x1 * scaleX);
        const scaledY1 = Math.round(y1 * scaleY);
        const { confidence } = region;
        const isActive = activeRegionId === region.id;
        const isFilterMatch = isRegionFilterMatch(region, regionFilter);
        const flagged = showLowConfidence && isLowConfidence(region);

        return (
          <div
            key={region.id}
            data-region-id={region.id}
            className={cn(
              'absolute border-2 pointer-events-auto transition-colors cursor-pointer',
              isActive
                ? 'border-blue-500 bg-blue-500/20 z-20 ring-2 ring-blue-400'
                : isFilterMatch
                  ? 'border-indigo-500 bg-indigo-500/20 z-15 ring-1 ring-indigo-400'
                  : flagged
                    ? 'border-yellow-500 bg-yellow-500/15 z-10 hover:bg-yellow-500/25'
                    : 'border-transparent hover:border-blue-300 hover:bg-blue-300/10 z-10'
            )}
            style={{
              left: scaledX0,
              top: scaledY0,
              width: Math.max(scaledX1 - scaledX0, 2),
              height: Math.max(scaledY1 - scaledY0, 2),
            }}
            onClick={() => setActiveRegionId(isActive ? null : region.id)}
            onMouseEnter={() => setActiveRegionId(region.id)}
            onMouseLeave={() => {
              if (activeRegionId === region.id) setActiveRegionId(null);
            }}
          >
            {confidence != null && (
              <span
                className={cn(
                  'absolute left-0 top-0 -translate-y-full rounded-sm px-1 text-[10px] leading-4 whitespace-nowrap',
                  isActive
                    ? 'bg-blue-600 text-white'
                    : flagged
                      ? 'bg-yellow-600 text-white'
                      : 'bg-transparent text-transparent'
                )}
              >
                {(confidence <= 1 ? confidence * 100 : confidence).toFixed(0)}%
              </span>
            )}
          </div>
        );
      })}
      {tableCells.map(({ cell, tableId, regionId }) => {
        const scaledX0 = Math.round(cell.bbox.x0 * scaleX);
        const scaledY0 = Math.round(cell.bbox.y0 * scaleY);
        const scaledX1 = Math.round(cell.bbox.x1 * scaleX);
        const scaledY1 = Math.round(cell.bbox.y1 * scaleY);
        const isHighlighted = highlightCellId === cell.id;

        return (
          <div
            key={cell.id}
            ref={isHighlighted ? highlightedCellRef : undefined}
            data-table-cell-id={cell.id}
            data-table-id={tableId}
            data-page-number={cell.page_number}
            data-highlighted={isHighlighted ? 'true' : 'false'}
            aria-label={
              cell.text
                ? `Table cell: ${cell.text}`
                : `Table cell row ${cell.row + 1}, column ${cell.col + 1}`
            }
            className={cn(
              'absolute pointer-events-auto transition-colors cursor-pointer',
              isHighlighted
                ? 'border-2 border-amber-500 bg-amber-400/30 ring-2 ring-amber-400 z-30'
                : 'border border-sky-500/60 bg-sky-500/5 hover:border-amber-500 hover:bg-amber-400/15 z-[25]'
            )}
            style={{
              left: scaledX0,
              top: scaledY0,
              width: Math.max(scaledX1 - scaledX0, 2),
              height: Math.max(scaledY1 - scaledY0, 2),
            }}
            onClick={(event) => {
              event.stopPropagation();
              setHighlightCellId(isHighlighted ? null : cell.id);
              if (regionId) {
                setActiveRegionId(isHighlighted ? null : regionId);
              }
            }}
            onMouseEnter={() => {
              if (regionId) setActiveRegionId(regionId);
            }}
            onMouseLeave={() => {
              if (regionId && activeRegionId === regionId) {
                setActiveRegionId(null);
              }
            }}
          />
        );
      })}
    </div>
  );
}
