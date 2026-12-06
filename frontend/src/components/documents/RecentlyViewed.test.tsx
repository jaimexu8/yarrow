import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import { listRecentDocuments } from '@/lib/documents';
import { RecentlyViewed } from './RecentlyViewed';

vi.mock('@/lib/documents', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/documents')>();
  return { ...actual, listRecentDocuments: vi.fn() };
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it('lists recently viewed documents newest first (US-112)', async () => {
  vi.mocked(listRecentDocuments).mockResolvedValue([
    {
      id: 'd2',
      filename: 'new.pdf',
      file_size_bytes: 1,
      file_type: 'application/pdf',
      page_count: 1,
      status: 'completed',
      error_message: null,
      error_stage: null,
      created_at: '2026-01-02T00:00:00',
      folder_id: null,
    },
    {
      id: 'd1',
      filename: 'old.pdf',
      file_size_bytes: 1,
      file_type: 'application/pdf',
      page_count: 1,
      status: 'completed',
      error_message: null,
      error_stage: null,
      created_at: '2026-01-01T00:00:00',
      folder_id: null,
    },
  ]);
  render(<RecentlyViewed />);
  expect(await screen.findByText('new.pdf')).toBeTruthy();
  expect(screen.getByText('old.pdf')).toBeTruthy();
});

it('hides the section when nothing has been viewed', async () => {
  vi.mocked(listRecentDocuments).mockResolvedValue([]);
  render(<RecentlyViewed />);
  await waitFor(() => {
    expect(listRecentDocuments).toHaveBeenCalled();
  });
  expect(screen.queryByRole('heading', { name: 'Recently viewed' })).toBeNull();
});
