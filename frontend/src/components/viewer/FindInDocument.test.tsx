import { afterEach, expect, it, vi } from 'vitest';
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { findInDocument } from '@/lib/documentSearch';
import { FindInDocument } from './FindInDocument';

const { setHighlight, setMode, tree, highlight } = vi.hoisted(() => {
  const highlight = {
    regionId: null as string | null,
    query: '',
    cellId: null as string | null,
  };
  return {
    highlight,
    setHighlight: vi.fn(
      (
        regionId: string | null,
        query: string,
        cellId: string | null = null
      ) => {
        highlight.regionId = regionId;
        highlight.query = query;
        highlight.cellId = cellId;
      }
    ),
    setMode: vi.fn(),
    tree: { pages: [] as unknown[] },
  };
});

vi.mock('@/lib/documentSearch', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/documentSearch')>();
  return {
    ...actual,
    findInDocument: vi.fn(),
  };
});

vi.mock('./ViewerContext', () => ({
  useViewer: () => ({
    document: { id: 'doc-1' },
    tree,
    mode: 'split',
    highlightRegionId: highlight.regionId,
    highlightQuery: highlight.query,
    highlightCellId: highlight.cellId,
    setHighlight,
    setMode,
  }),
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  highlight.regionId = null;
  highlight.query = '';
  highlight.cellId = null;
});

it('navigates to the first match when a query is sent (US-94)', async () => {
  vi.mocked(findInDocument).mockResolvedValue([
    { regionId: 'r1', pageNumber: 1, cellId: null },
    { regionId: 'r2', pageNumber: 2, cellId: null },
  ]);

  render(<FindInDocument />);
  const input = screen.getByLabelText('Find in this document');
  fireEvent.change(input, { target: { value: 'quarterly' } });

  await waitFor(() => {
    expect(findInDocument).toHaveBeenCalledWith('doc-1', 'quarterly');
  });
  await waitFor(() => {
    expect(setHighlight).toHaveBeenCalledWith('r1', 'quarterly', null);
  });
  expect(screen.getByText('1 of 2')).toBeTruthy();
});

it('moves to the next match on Enter and wraps (US-94)', async () => {
  vi.mocked(findInDocument).mockResolvedValue([
    { regionId: 'r1', pageNumber: 1, cellId: 'c1' },
    { regionId: 'r1', pageNumber: 1, cellId: 'c2' },
  ]);

  const { rerender } = render(<FindInDocument />);
  const input = screen.getByLabelText('Find in this document');
  fireEvent.change(input, { target: { value: 'as a user' } });
  await waitFor(() => {
    expect(setHighlight).toHaveBeenCalledWith('r1', 'as a user', 'c1');
  });
  expect(screen.getByText('1 of 2')).toBeTruthy();

  setHighlight.mockClear();
  rerender(<FindInDocument />);
  fireEvent.keyDown(screen.getByLabelText('Find in this document'), {
    key: 'Enter',
  });
  expect(setHighlight).toHaveBeenCalledWith('r1', 'as a user', 'c2');
  expect(screen.getByText('2 of 2')).toBeTruthy();

  setHighlight.mockClear();
  rerender(<FindInDocument />);
  fireEvent.keyDown(screen.getByLabelText('Find in this document'), {
    key: 'Enter',
  });
  expect(setHighlight).toHaveBeenCalledWith('r1', 'as a user', 'c1');
  expect(screen.getByText('1 of 2')).toBeTruthy();
});

it('does not change the highlight target when there are no matches (US-94)', async () => {
  vi.mocked(findInDocument).mockResolvedValue([]);

  render(<FindInDocument />);
  const input = screen.getByLabelText('Find in this document');
  fireEvent.change(input, { target: { value: 'zebra' } });

  await waitFor(() => {
    expect(findInDocument).toHaveBeenCalledWith('doc-1', 'zebra');
  });
  await waitFor(() => {
    expect(setHighlight).toHaveBeenCalledWith(null, 'zebra');
  });
  expect(screen.getByText('No matches')).toBeTruthy();

  setHighlight.mockClear();
  fireEvent.keyDown(input, { key: 'Enter' });
  expect(setHighlight).not.toHaveBeenCalled();
});
