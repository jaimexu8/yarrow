import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from '@testing-library/react';
import type { DocumentSummary } from '@/lib/documents';
import type {
  DocumentTree,
  PageNode,
  RegionNode,
  TableCellNode,
  TableNode,
} from '@/lib/viewer';
import { BoundingBoxCanvas } from './BoundingBoxCanvas';
import { ViewerProvider, useViewer } from './ViewerContext';
import { ViewerHeader } from './ViewerHeader';
import { PageFrame } from './PageView';
import { RegionBlock } from './regionRenderers';

afterEach(cleanup);

function makeRegion(
  id: string,
  bbox: { x0: number; y0: number; x1: number; y1: number },
  confidence: number = 0.95
): RegionNode {
  return {
    id,
    page_number: 1,
    reading_order: 0,
    region_type: 'paragraph',
    bbox,
    confidence,
    text: `Text of ${id}`,
    text_confidence: confidence,
    table_id: null,
    region_table_id: null,
    is_first_table_part: false,
    image_key: null,
    caption: null,
  };
}

function makePage(
  page_number: number = 1,
  width: number = 1000,
  height: number = 2000,
  regions: RegionNode[] = []
): PageNode {
  return {
    page_number,
    width,
    height,
    status: 'completed',
    error_message: null,
    image_key: null,
    has_thumbnail: false,
    regions,
    warnings: [],
  };
}

const DOCUMENT: DocumentSummary = {
  id: 'doc-zoom-test',
  filename: 'zoom-spec.pdf',
  page_count: 1,
  status: 'completed',
} as DocumentSummary;

function makeTree(pageNode: PageNode): DocumentTree {
  return {
    schema_version: 1,
    generated_at: '2026-11-27T00:00:00Z',
    document: DOCUMENT,
    pages_included: [pageNode.page_number],
    can_edit: true,
    pages: [pageNode],
    tables: [],
    stats: {
      page_count: 1,
      high_confidence_page_count: 1,
      region_count: pageNode.regions.length,
      table_count: 0,
      stitched_table_count: 0,
      warning_count: 0,
    },
  } as DocumentTree;
}

function renderCanvas(
  pageNode: PageNode,
  displayWidth: number,
  displayHeight: number,
  initialZoom: number = 1.0
) {
  const tree = makeTree(pageNode);
  return render(
    <ViewerProvider
      document={DOCUMENT}
      tree={tree}
      refresh={() => {}}
      initialZoom={initialZoom}
    >
      <BoundingBoxCanvas
        page={pageNode}
        pageNumber={pageNode.page_number}
        displayWidth={displayWidth}
        displayHeight={displayHeight}
      />
    </ViewerProvider>
  );
}

function parseBoxPixels(element: HTMLElement) {
  const left = parseInt(element.style.left, 10);
  const top = parseInt(element.style.top, 10);
  const width = parseInt(element.style.width, 10);
  const height = parseInt(element.style.height, 10);
  return {
    left,
    top,
    width,
    height,
    corners: {
      topLeft: { x: left, y: top },
      topRight: { x: left + width, y: top },
      bottomLeft: { x: left, y: top + height },
      bottomRight: { x: left + width, y: top + height },
    },
  };
}

describe('BoundingBoxCanvas zoom alignment', () => {
  it('renders bounding boxes with correct 4 corners at 100% zoom', () => {
    // Page: 1000 x 2000
    // Display: 500 x 1000 (scaleX = 0.5, scaleY = 0.5)
    // Bbox: (100, 200, 500, 800)
    const region = makeRegion('r1', { x0: 100, y0: 200, x1: 500, y1: 800 });
    const page = makePage(1, 1000, 2000, [region]);

    renderCanvas(page, 500, 1000);

    const box = document.querySelector(
      '[data-region-id="r1"]'
    ) as HTMLElement | null;
    expect(box).not.toBeNull();

    const { left, top, width, height, corners } = parseBoxPixels(box!);
    expect(left).toBe(50);
    expect(top).toBe(100);
    expect(width).toBe(200);
    expect(height).toBe(300);

    // Four corners check
    expect(corners.topLeft).toEqual({ x: 50, y: 100 });
    expect(corners.topRight).toEqual({ x: 250, y: 100 });
    expect(corners.bottomLeft).toEqual({ x: 50, y: 400 });
    expect(corners.bottomRight).toEqual({ x: 250, y: 400 });
  });

  it('enlarges bounding boxes when zooming in and four corners remain in place relative to document', () => {
    // Page: 1000 x 2000
    // 100% zoom display: 500 x 1000 (scale: 0.5)
    // 150% zoom display: 750 x 1500 (scale: 0.75)
    // 200% zoom display: 1000 x 2000 (scale: 1.0)
    const region = makeRegion('r1', { x0: 200, y0: 400, x1: 600, y1: 1200 });
    const page = makePage(1, 1000, 2000, [region]);

    // Zoom 100%: display 500 x 1000
    const { unmount } = renderCanvas(page, 500, 1000, 1.0);
    const box100 = parseBoxPixels(
      document.querySelector('[data-region-id="r1"]') as HTMLElement
    );
    expect(box100.left).toBe(100);
    expect(box100.top).toBe(200);
    expect(box100.width).toBe(200);
    expect(box100.height).toBe(400);
    expect(box100.corners.topLeft).toEqual({ x: 100, y: 200 });
    expect(box100.corners.topRight).toEqual({ x: 300, y: 200 });
    expect(box100.corners.bottomLeft).toEqual({ x: 100, y: 600 });
    expect(box100.corners.bottomRight).toEqual({ x: 300, y: 600 });
    unmount();

    // Zoom 150% (enlarged): display 750 x 1500
    const { unmount: unmount150 } = renderCanvas(page, 750, 1500, 1.5);
    const box150 = parseBoxPixels(
      document.querySelector('[data-region-id="r1"]') as HTMLElement
    );
    expect(box150.left).toBe(150);
    expect(box150.top).toBe(300);
    expect(box150.width).toBe(300);
    expect(box150.height).toBe(600);
    expect(box150.width).toBeGreaterThan(box100.width);
    expect(box150.height).toBeGreaterThan(box100.height);
    // Four corners scale exactly 1.5x relative to the 100% position
    expect(box150.corners.topLeft).toEqual({ x: 150, y: 300 });
    expect(box150.corners.topRight).toEqual({ x: 450, y: 300 });
    expect(box150.corners.bottomLeft).toEqual({ x: 150, y: 900 });
    expect(box150.corners.bottomRight).toEqual({ x: 450, y: 900 });
    unmount150();

    // Zoom 200% (enlarged further): display 1000 x 2000
    renderCanvas(page, 1000, 2000, 2.0);
    const box200 = parseBoxPixels(
      document.querySelector('[data-region-id="r1"]') as HTMLElement
    );
    expect(box200.left).toBe(200);
    expect(box200.top).toBe(400);
    expect(box200.width).toBe(400);
    expect(box200.height).toBe(800);
    expect(box200.corners.topLeft).toEqual({ x: 200, y: 400 });
    expect(box200.corners.topRight).toEqual({ x: 600, y: 400 });
    expect(box200.corners.bottomLeft).toEqual({ x: 200, y: 1200 });
    expect(box200.corners.bottomRight).toEqual({ x: 600, y: 1200 });
  });

  it('shrinks bounding boxes when zooming out and four corners remain in place relative to document', () => {
    // Page: 1000 x 2000
    // 100% zoom: display 800 x 1600 (scale: 0.8)
    // 50% zoom: display 400 x 800 (scale: 0.4)
    const region = makeRegion('r2', { x0: 100, y0: 200, x1: 500, y1: 600 });
    const page = makePage(1, 1000, 2000, [region]);

    const { unmount } = renderCanvas(page, 800, 1600, 1.0);
    const box100 = parseBoxPixels(
      document.querySelector('[data-region-id="r2"]') as HTMLElement
    );
    expect(box100.left).toBe(80);
    expect(box100.top).toBe(160);
    expect(box100.width).toBe(320);
    expect(box100.height).toBe(320);
    unmount();

    // Zoom out to 50%
    renderCanvas(page, 400, 800, 0.5);
    const box50 = parseBoxPixels(
      document.querySelector('[data-region-id="r2"]') as HTMLElement
    );
    expect(box50.left).toBe(40);
    expect(box50.top).toBe(80);
    expect(box50.width).toBe(160);
    expect(box50.height).toBe(160);
    expect(box50.width).toBeLessThan(box100.width);
    expect(box50.height).toBeLessThan(box100.height);
    // Four corners check at 50%
    expect(box50.corners.topLeft).toEqual({ x: 40, y: 80 });
    expect(box50.corners.topRight).toEqual({ x: 200, y: 80 });
    expect(box50.corners.bottomLeft).toEqual({ x: 40, y: 240 });
    expect(box50.corners.bottomRight).toEqual({ x: 200, y: 240 });
  });

  it('updates bounding box positions when window size or orientation changes while zoomed in', () => {
    // Zoomed in at 150%: initial window width gives display width 900 x 1800
    const region = makeRegion('r3', { x0: 200, y0: 300, x1: 600, y1: 700 });
    const page = makePage(1, 1000, 2000, [region]);
    const tree = makeTree(page);

    function ResizableViewer({
      width,
      height,
    }: {
      width: number;
      height: number;
    }) {
      return (
        <ViewerProvider
          document={DOCUMENT}
          tree={tree}
          refresh={() => {}}
          initialZoom={1.5}
        >
          <BoundingBoxCanvas
            page={page}
            pageNumber={1}
            displayWidth={width}
            displayHeight={height}
          />
        </ViewerProvider>
      );
    }

    const { rerender } = render(<ResizableViewer width={900} height={1800} />);
    const initialBox = parseBoxPixels(
      document.querySelector('[data-region-id="r3"]') as HTMLElement
    );
    expect(initialBox.left).toBe(180);
    expect(initialBox.top).toBe(270);
    expect(initialBox.width).toBe(360);
    expect(initialBox.height).toBe(360);
    expect(initialBox.corners.topLeft).toEqual({ x: 180, y: 270 });
    expect(initialBox.corners.bottomRight).toEqual({ x: 540, y: 630 });

    // Window resized / layout changed while zoomed in:
    // e.g. sidebar collapsed or orientation changed to landscape: width increases to 1200 x 2400
    rerender(<ResizableViewer width={1200} height={2400} />);
    const resizedBox = parseBoxPixels(
      document.querySelector('[data-region-id="r3"]') as HTMLElement
    );
    expect(resizedBox.left).toBe(240);
    expect(resizedBox.top).toBe(360);
    expect(resizedBox.width).toBe(480);
    expect(resizedBox.height).toBe(480);
    expect(resizedBox.corners.topLeft).toEqual({ x: 240, y: 360 });
    expect(resizedBox.corners.bottomRight).toEqual({ x: 720, y: 840 });

    // Orientation changed to portrait/narrow: width decreases to 600 x 1200
    rerender(<ResizableViewer width={600} height={1200} />);
    const narrowBox = parseBoxPixels(
      document.querySelector('[data-region-id="r3"]') as HTMLElement
    );
    expect(narrowBox.left).toBe(120);
    expect(narrowBox.top).toBe(180);
    expect(narrowBox.width).toBe(240);
    expect(narrowBox.height).toBe(240);
    expect(narrowBox.corners.topLeft).toEqual({ x: 120, y: 180 });
    expect(narrowBox.corners.bottomRight).toEqual({ x: 360, y: 420 });
  });

  it('clamps minimum width and height to 2px for zero-dimension regions', () => {
    const region = makeRegion('r-tiny', { x0: 50, y0: 50, x1: 50, y1: 50 });
    const page = makePage(1, 1000, 1000, [region]);

    renderCanvas(page, 500, 500);

    const box = parseBoxPixels(
      document.querySelector('[data-region-id="r-tiny"]') as HTMLElement
    );
    expect(box.left).toBe(25);
    expect(box.top).toBe(25);
    expect(box.width).toBe(2);
    expect(box.height).toBe(2);
  });

  it('renders nothing when display dimensions or page dimensions are non-positive', () => {
    const region = makeRegion('r-none', { x0: 10, y0: 10, x1: 50, y1: 50 });
    const page = makePage(1, 1000, 1000, [region]);

    const { unmount } = renderCanvas(page, 0, 0);
    expect(document.querySelector('[data-region-id="r-none"]')).toBeNull();
    unmount();

    renderCanvas(page, -100, -100);
    expect(document.querySelector('[data-region-id="r-none"]')).toBeNull();
  });

  it('handles active region selection on click and hover', () => {
    const region = makeRegion(
      'r-active',
      { x0: 100, y0: 100, x1: 300, y1: 300 },
      0.88
    );
    const page = makePage(1, 1000, 1000, [region]);

    renderCanvas(page, 500, 500);
    const box = document.querySelector(
      '[data-region-id="r-active"]'
    ) as HTMLElement;

    expect(box.className).toContain('border-transparent');

    fireEvent.click(box);
    expect(box.className).toContain('border-blue-500');

    // Clicking again deselects
    fireEvent.click(box);
    expect(box.className).toContain('border-transparent');
  });
});

describe('Zoom controls in ViewerHeader', () => {
  function HeaderWithContext({ initialZoom = 1.0 }: { initialZoom?: number }) {
    const page = makePage();
    const tree = makeTree(page);
    return (
      <ViewerProvider
        document={DOCUMENT}
        tree={tree}
        refresh={() => {}}
        initialZoom={initialZoom}
      >
        <ViewerHeader />
      </ViewerProvider>
    );
  }

  it('displays initial zoom percentage', () => {
    render(<HeaderWithContext initialZoom={1.0} />);
    expect(
      screen.getByRole('button', { name: /Reset zoom, currently 100%/i })
    ).toBeDefined();
    expect(screen.getByText('100%')).toBeDefined();
  });

  it('zooms in when clicking Zoom in button and updates display', () => {
    render(<HeaderWithContext initialZoom={1.0} />);
    const zoomInBtn = screen.getByRole('button', { name: 'Zoom in' });

    fireEvent.click(zoomInBtn);
    expect(screen.getByText('125%')).toBeDefined();

    fireEvent.click(zoomInBtn);
    expect(screen.getByText('150%')).toBeDefined();
  });

  it('zooms out when clicking Zoom out button and updates display', () => {
    render(<HeaderWithContext initialZoom={1.0} />);
    const zoomOutBtn = screen.getByRole('button', { name: 'Zoom out' });

    fireEvent.click(zoomOutBtn);
    expect(screen.getByText('75%')).toBeDefined();

    fireEvent.click(zoomOutBtn);
    expect(screen.getByText('50%')).toBeDefined();
  });

  it('resets zoom to 100% when clicking the percentage button', () => {
    render(<HeaderWithContext initialZoom={1.75} />);
    const resetBtn = screen.getByRole('button', {
      name: /Reset zoom, currently 175%/i,
    });
    expect(screen.getByText('175%')).toBeDefined();

    fireEvent.click(resetBtn);
    expect(screen.getByText('100%')).toBeDefined();
  });

  it('disables zoom out at minimum zoom (50%) and zoom in at maximum zoom (300%)', () => {
    const { unmount } = render(<HeaderWithContext initialZoom={0.5} />);
    const zoomOutBtn = screen.getByRole('button', { name: 'Zoom out' });
    expect(zoomOutBtn.hasAttribute('disabled')).toBe(true);
    unmount();

    render(<HeaderWithContext initialZoom={3.0} />);
    const zoomInBtn = screen.getByRole('button', { name: 'Zoom in' });
    expect(zoomInBtn.hasAttribute('disabled')).toBe(true);
  });
});

describe('PageFrame and ResizeObserver layout scaling', () => {
  it('updates overlay display dimensions when frame element resizes', () => {
    let resizeCallback: ResizeObserverCallback | null = null;
    class MockResizeObserver {
      constructor(callback: ResizeObserverCallback) {
        resizeCallback = callback;
      }
      observe() {}
      disconnect() {}
      unobserve() {}
    }
    vi.stubGlobal('ResizeObserver', MockResizeObserver);

    const region = makeRegion('r-frame', {
      x0: 100,
      y0: 200,
      x1: 500,
      y1: 800,
    });
    const page = makePage(1, 1000, 2000, [region]);
    const tree = makeTree(page);

    render(
      <ViewerProvider document={DOCUMENT} tree={tree} refresh={() => {}}>
        <PageFrame
          pageNumber={1}
          aspectRatio={0.5}
          renderOverlay={(info) => <BoundingBoxCanvas {...info} />}
        >
          <div data-testid="page-content" />
        </PageFrame>
      </ViewerProvider>
    );

    // Initially size is 0, so overlay is not rendered
    expect(document.querySelector('[data-region-id="r-frame"]')).toBeNull();

    // Trigger ResizeObserver with 100% zoom (e.g. 500 x 1000)
    expect(resizeCallback).not.toBeNull();
    act(() => {
      resizeCallback!(
        [
          {
            contentRect: { width: 500, height: 1000 },
          } as ResizeObserverEntry,
        ],
        {} as ResizeObserver
      );
    });

    const box1 = parseBoxPixels(
      document.querySelector('[data-region-id="r-frame"]') as HTMLElement
    );
    expect(box1.left).toBe(50);
    expect(box1.top).toBe(100);
    expect(box1.width).toBe(200);
    expect(box1.height).toBe(300);

    // Zoom in triggers ResizeObserver with 200% zoom (1000 x 2000)
    act(() => {
      resizeCallback!(
        [
          {
            contentRect: { width: 1000, height: 2000 },
          } as ResizeObserverEntry,
        ],
        {} as ResizeObserver
      );
    });

    const box2 = parseBoxPixels(
      document.querySelector('[data-region-id="r-frame"]') as HTMLElement
    );
    expect(box2.left).toBe(100);
    expect(box2.top).toBe(200);
    expect(box2.width).toBe(400);
    expect(box2.height).toBe(600);
    expect(box2.corners.topLeft).toEqual({ x: 100, y: 200 });
    expect(box2.corners.bottomRight).toEqual({ x: 500, y: 800 });

    vi.unstubAllGlobals();
  });
});

function makeTableCell(
  id: string,
  row: number,
  col: number,
  text: string,
  bbox: { x0: number; y0: number; x1: number; y1: number },
  page_number: number = 1,
  region_table_id: string = 'rt-1'
): TableCellNode {
  return {
    id,
    row,
    col,
    row_span: 1,
    col_span: 1,
    text,
    is_header: row === 0,
    bbox,
    page_number,
    region_table_id,
    confidence: 0.95,
  };
}

function makeTableRegion(
  id: string,
  page_number: number,
  region_table_id: string,
  bbox: { x0: number; y0: number; x1: number; y1: number },
  is_first_table_part: boolean
): RegionNode {
  return {
    id,
    page_number,
    reading_order: 0,
    region_type: 'table',
    bbox,
    confidence: 0.95,
    text: null,
    text_confidence: null,
    table_id: 'table-1',
    region_table_id,
    is_first_table_part,
    image_key: null,
    caption: null,
  };
}

describe('Table cell bounding boxes and highlighting (US-91)', () => {
  it('draws an aligned bounding box for each table cell and scales with zoom and resize', () => {
    const region = makeTableRegion(
      'region-t1',
      1,
      'rt-1',
      { x0: 100, y0: 200, x1: 700, y1: 600 },
      true
    );
    const page = makePage(1, 1000, 2000, [region]);
    const cells = [
      makeTableCell('c-0-0', 0, 0, 'Metric', {
        x0: 100,
        y0: 200,
        x1: 300,
        y1: 300,
      }),
      makeTableCell('c-0-1', 0, 1, 'Value', {
        x0: 300,
        y0: 200,
        x1: 700,
        y1: 300,
      }),
      makeTableCell('c-1-0', 1, 0, 'Revenue', {
        x0: 100,
        y0: 300,
        x1: 300,
        y1: 600,
      }),
      makeTableCell('c-1-1', 1, 1, '4200', {
        x0: 300,
        y0: 300,
        x1: 700,
        y1: 600,
      }),
    ];
    const table: TableNode = {
      id: 'table-1',
      title: null,
      row_count: 2,
      col_count: 2,
      is_stitched: false,
      has_spans: false,
      first_page: 1,
      last_page: 1,
      parts: [
        {
          region_table_id: 'rt-1',
          region_id: 'region-t1',
          page_number: 1,
          reading_order: 0,
          row_start: 0,
          row_end: 1,
          col_start: 0,
          col_end: 1,
        },
      ],
      row_sources: [
        { row: 0, page_number: 1 },
        { row: 1, page_number: 1 },
      ],
      cells,
    };
    const tree: DocumentTree = {
      ...makeTree(page),
      tables: [table],
      stats: {
        ...makeTree(page).stats,
        table_count: 1,
      },
    };

    function Harness({ width, height }: { width: number; height: number }) {
      return (
        <ViewerProvider document={DOCUMENT} tree={tree} refresh={() => {}}>
          <BoundingBoxCanvas
            page={page}
            pageNumber={1}
            displayWidth={width}
            displayHeight={height}
          />
        </ViewerProvider>
      );
    }

    const { rerender } = render(<Harness width={500} height={1000} />);

    // Every table cell has its own visible bounding box
    for (const cell of cells) {
      const overlay = document.querySelector(
        `[data-table-cell-id="${cell.id}"]`
      ) as HTMLElement | null;
      expect(overlay).not.toBeNull();
      expect(overlay!.className).toContain('border-sky-500/60');
    }

    const rev100 = parseBoxPixels(
      document.querySelector('[data-table-cell-id="c-1-0"]') as HTMLElement
    );
    expect(rev100.left).toBe(50);
    expect(rev100.top).toBe(150);
    expect(rev100.width).toBe(100);
    expect(rev100.height).toBe(150);

    // Zoom in / resize doubles display size -> cell box doubles in place
    rerender(<Harness width={1000} height={2000} />);
    const rev200 = parseBoxPixels(
      document.querySelector('[data-table-cell-id="c-1-0"]') as HTMLElement
    );
    expect(rev200.left).toBe(100);
    expect(rev200.top).toBe(300);
    expect(rev200.width).toBe(200);
    expect(rev200.height).toBe(300);
    expect(rev200.corners.bottomRight).toEqual({ x: 300, y: 600 });
  });

  it('highlights the matching cell on the original page when clicked in the extracted table', () => {
    const region = makeTableRegion(
      'region-t1',
      1,
      'rt-1',
      { x0: 100, y0: 200, x1: 700, y1: 600 },
      true
    );
    const page = makePage(1, 1000, 2000, [region]);
    const cells = [
      makeTableCell('c-0-0', 0, 0, 'Item', {
        x0: 100,
        y0: 200,
        x1: 400,
        y1: 400,
      }),
      makeTableCell('c-0-1', 0, 1, 'Cost', {
        x0: 400,
        y0: 200,
        x1: 700,
        y1: 400,
      }),
      makeTableCell('c-1-0', 1, 0, 'Widget', {
        x0: 100,
        y0: 400,
        x1: 400,
        y1: 600,
      }),
      makeTableCell('c-1-1', 1, 1, '$25', {
        x0: 400,
        y0: 400,
        x1: 700,
        y1: 600,
      }),
    ];
    const table: TableNode = {
      id: 'table-1',
      title: null,
      row_count: 2,
      col_count: 2,
      is_stitched: false,
      has_spans: false,
      first_page: 1,
      last_page: 1,
      parts: [
        {
          region_table_id: 'rt-1',
          region_id: 'region-t1',
          page_number: 1,
          reading_order: 0,
          row_start: 0,
          row_end: 1,
          col_start: 0,
          col_end: 1,
        },
      ],
      row_sources: [
        { row: 0, page_number: 1 },
        { row: 1, page_number: 1 },
      ],
      cells,
    };
    const tree: DocumentTree = {
      ...makeTree(page),
      tables: [table],
      stats: { ...makeTree(page).stats, table_count: 1 },
    };

    render(
      <ViewerProvider document={DOCUMENT} tree={tree} refresh={() => {}}>
        <BoundingBoxCanvas
          page={page}
          pageNumber={1}
          displayWidth={500}
          displayHeight={1000}
        />
        <RegionBlock region={region} context={{ table, captioned: false }} />
      </ViewerProvider>
    );

    const widgetCell = document.querySelector(
      '[data-cell-id="c-1-0"]'
    ) as HTMLElement;
    const widgetOverlay = document.querySelector(
      '[data-table-cell-id="c-1-0"]'
    ) as HTMLElement;
    const costOverlay = document.querySelector(
      '[data-table-cell-id="c-1-1"]'
    ) as HTMLElement;

    expect(widgetOverlay.dataset.highlighted).toBe('false');

    fireEvent.click(widgetCell);
    expect(widgetOverlay.dataset.highlighted).toBe('true');
    expect(widgetOverlay.className).toContain('border-amber-500');
    expect(costOverlay.dataset.highlighted).toBe('false');

    // Clicking another cell moves the highlight
    const costCell = document.querySelector(
      '[data-cell-id="c-1-1"]'
    ) as HTMLElement;
    fireEvent.click(costCell);
    expect(widgetOverlay.dataset.highlighted).toBe('false');
    expect(costOverlay.dataset.highlighted).toBe('true');
  });

  it('highlights the cell on the second page when clicking a second-page cell in a multi-page table', () => {
    const regionP1 = makeTableRegion(
      'region-p1',
      1,
      'rt-p1',
      { x0: 100, y0: 1200, x1: 900, y1: 1800 },
      true
    );
    const regionP2 = makeTableRegion(
      'region-p2',
      2,
      'rt-p2',
      { x0: 100, y0: 100, x1: 900, y1: 700 },
      false
    );
    const page1 = makePage(1, 1000, 2000, [regionP1]);
    const page2 = makePage(2, 1000, 2000, [regionP2]);

    const cells = [
      makeTableCell(
        'p1-c0',
        0,
        0,
        'Header',
        { x0: 100, y0: 1200, x1: 500, y1: 1500 },
        1,
        'rt-p1'
      ),
      makeTableCell(
        'p1-c1',
        0,
        1,
        'Score',
        { x0: 500, y0: 1200, x1: 900, y1: 1500 },
        1,
        'rt-p1'
      ),
      makeTableCell(
        'p2-c0',
        1,
        0,
        'Page Two Row',
        { x0: 100, y0: 100, x1: 500, y1: 400 },
        2,
        'rt-p2'
      ),
      makeTableCell(
        'p2-c1',
        1,
        1,
        '99',
        { x0: 500, y0: 100, x1: 900, y1: 400 },
        2,
        'rt-p2'
      ),
    ];
    const table: TableNode = {
      id: 'table-1',
      title: null,
      row_count: 2,
      col_count: 2,
      is_stitched: true,
      has_spans: false,
      first_page: 1,
      last_page: 2,
      parts: [
        {
          region_table_id: 'rt-p1',
          region_id: 'region-p1',
          page_number: 1,
          reading_order: 0,
          row_start: 0,
          row_end: 0,
          col_start: 0,
          col_end: 1,
        },
        {
          region_table_id: 'rt-p2',
          region_id: 'region-p2',
          page_number: 2,
          reading_order: 1,
          row_start: 1,
          row_end: 1,
          col_start: 0,
          col_end: 1,
        },
      ],
      row_sources: [
        { row: 0, page_number: 1 },
        { row: 1, page_number: 2 },
      ],
      cells,
    };

    const doc: DocumentSummary = {
      ...DOCUMENT,
      page_count: 2,
    } as DocumentSummary;
    const tree: DocumentTree = {
      ...makeTree(page1),
      document: doc,
      pages_included: [1, 2],
      pages: [page1, page2],
      tables: [table],
      stats: {
        page_count: 2,
        high_confidence_page_count: 2,
        region_count: 2,
        table_count: 1,
        stitched_table_count: 1,
        warning_count: 0,
      },
    };

    function CurrentPageProbe() {
      const { currentPage } = useViewer();
      return <span data-testid="current-page">{currentPage}</span>;
    }

    render(
      <ViewerProvider document={doc} tree={tree} refresh={() => {}}>
        <CurrentPageProbe />
        <div data-testid="page-1-canvas">
          <BoundingBoxCanvas
            page={page1}
            pageNumber={1}
            displayWidth={500}
            displayHeight={1000}
          />
        </div>
        <div data-testid="page-2-canvas">
          <BoundingBoxCanvas
            page={page2}
            pageNumber={2}
            displayWidth={500}
            displayHeight={1000}
          />
        </div>
        <RegionBlock region={regionP1} context={{ table, captioned: false }} />
      </ViewerProvider>
    );

    const p1Canvas = screen.getByTestId('page-1-canvas');
    const p2Canvas = screen.getByTestId('page-2-canvas');

    // Page 1 only draws page-1 cells; page 2 only draws page-2 cells
    expect(
      p1Canvas.querySelector('[data-table-cell-id="p1-c0"]')
    ).not.toBeNull();
    expect(p1Canvas.querySelector('[data-table-cell-id="p2-c1"]')).toBeNull();
    expect(
      p2Canvas.querySelector('[data-table-cell-id="p2-c1"]')
    ).not.toBeNull();
    expect(p2Canvas.querySelector('[data-table-cell-id="p1-c0"]')).toBeNull();

    // Click the second-page cell in the stitched extracted table (rendered under page 1)
    const p2Cell = document.querySelector(
      '[data-cell-id="p2-c1"]'
    ) as HTMLElement;
    fireEvent.click(p2Cell);

    // Current page moves to page 2 (not reset to page 1 by RegionBlock)
    expect(screen.getByTestId('current-page').textContent).toBe('2');

    // Highlight appears on page 2 at the cell's exact scaled position
    const p2Overlay = p2Canvas.querySelector(
      '[data-table-cell-id="p2-c1"]'
    ) as HTMLElement;
    expect(p2Overlay.dataset.highlighted).toBe('true');
    expect(p2Overlay.dataset.pageNumber).toBe('2');
    const box = parseBoxPixels(p2Overlay);
    expect(box.left).toBe(250);
    expect(box.top).toBe(50);
    expect(box.width).toBe(200);
    expect(box.height).toBe(150);

    // Page 1 cells remain unhighlighted
    expect(
      (p1Canvas.querySelector('[data-table-cell-id="p1-c0"]') as HTMLElement)
        .dataset.highlighted
    ).toBe('false');
  });
});
