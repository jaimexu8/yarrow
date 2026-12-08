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

const { setHighlight, setMode, tree } = vi.hoisted(() => ({
  setHighlight: vi.fn(),
  setMode: vi.fn(),
  tree: { pages: [] as unknown[] },
}));

vi.mock('@/lib/documentSearch', () => ({
  findInDocument: vi.fn(),
}));

vi.mock('./ViewerContext', () => ({
  useViewer: () => ({
    document: { id: 'doc-1' },
    tree,
    mode: 'split',
    highlightRegionId: null,
    highlightQuery: '',
    highlightCellId: null,
    setHighlight,
    setMode,
  }),
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it('navigates to the first match when a query is sent (US-94)', async () => {
  vi.mocked(findInDocument).mockResolvedValue([
    { regionId: 'r1', pageNumber: 1 },
    { regionId: 'r2', pageNumber: 2 },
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

it('moves to the next match on Enter (US-94)', async () => {
  vi.mocked(findInDocument).mockResolvedValue([
    { regionId: 'r1', pageNumber: 1 },
    { regionId: 'r2', pageNumber: 2 },
  ]);

  render(<FindInDocument />);
  const input = screen.getByLabelText('Find in this document');
  fireEvent.change(input, { target: { value: 'quarterly' } });
  await waitFor(() => {
    expect(setHighlight).toHaveBeenCalledWith('r1', 'quarterly', null);
  });

  setHighlight.mockClear();
  fireEvent.keyDown(input, { key: 'Enter' });
  expect(setHighlight).toHaveBeenCalledWith('r2', 'quarterly');
  expect(screen.getByText('2 of 2')).toBeTruthy();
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
