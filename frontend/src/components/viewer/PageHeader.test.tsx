import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import { cleanup, render, screen, within } from '@testing-library/react';
import type { PageState } from '@/lib/pageStatus';
import type { WarningNode } from '@/lib/viewer';
import { PageHeader } from './PageHeader';

const { viewer } = vi.hoisted(() => ({
  viewer: {
    pageStates: new Map<number, PageState>(),
    tree: null as {
      pages: { page_number: number; warnings: WarningNode[] }[];
    } | null,
  },
}));

vi.mock('./ViewerContext', () => ({ useViewer: () => viewer }));

beforeEach(() => {
  viewer.tree = {
    pages: [
      { page_number: 1, warnings: [] },
      {
        page_number: 2,
        warnings: [
          { warning_type: 'quality', message: 'Page contains handwriting' },
          { warning_type: 'quality', message: 'Image is blurry' },
        ],
      },
    ],
  };
});

afterEach(() => {
  cleanup();
});

test('lists the quality warnings of a flagged page', () => {
  render(<PageHeader pageNumber={2} />);
  const list = screen.getByRole('list', { name: 'Page 2 warnings' });
  const items = within(list).getAllByRole('listitem');
  expect(items.map((item) => item.textContent)).toEqual([
    'Handwriting',
    'Blurry',
  ]);
  expect(items[0].getAttribute('title')).toBe(
    'Handwritten text may be read less accurately.'
  );
});

test('shows no warnings for a clean page', () => {
  render(<PageHeader pageNumber={1} />);
  expect(screen.queryByRole('list')).toBeNull();
});

test('shows no warnings before the document tree loads', () => {
  viewer.tree = null;
  render(<PageHeader pageNumber={2} />);
  expect(screen.queryByRole('list')).toBeNull();
});
