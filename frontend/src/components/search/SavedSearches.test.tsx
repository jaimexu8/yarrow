import { afterEach, expect, it, vi } from 'vitest';
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { createSavedSearch, listSavedSearches } from '@/lib/savedSearches';
import { SavedSearches } from './SavedSearches';

vi.mock('@/lib/savedSearches', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/savedSearches')>();
  return {
    ...actual,
    listSavedSearches: vi.fn(),
    createSavedSearch: vi.fn(),
    renameSavedSearch: vi.fn(),
    deleteSavedSearch: vi.fn(),
  };
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it('saves the current search (US-111)', async () => {
  vi.mocked(listSavedSearches).mockResolvedValue([]);
  vi.mocked(createSavedSearch).mockResolvedValue({
    id: 's1',
    name: 'Invoices',
    query: 'costco',
    filters: { file_type: 'application/pdf' },
    created_at: '2026-01-01T00:00:00',
  });
  const onApply = vi.fn();
  render(
    <SavedSearches
      query="costco"
      filters={{ fileType: 'application/pdf' }}
      onApply={onApply}
    />
  );
  fireEvent.change(await screen.findByLabelText('Save search as'), {
    target: { value: 'Invoices' },
  });
  fireEvent.click(screen.getByRole('button', { name: 'Save search' }));
  await waitFor(() => {
    expect(createSavedSearch).toHaveBeenCalledWith({
      name: 'Invoices',
      query: 'costco',
      filters: { fileType: 'application/pdf' },
    });
  });
  expect(await screen.findByRole('button', { name: 'Invoices' })).toBeTruthy();
});

it('runs a saved search when it is clicked', async () => {
  vi.mocked(listSavedSearches).mockResolvedValue([
    {
      id: 's1',
      name: 'Invoices',
      query: 'costco',
      filters: { file_type: 'application/pdf', sort: 'name' },
      created_at: '2026-01-01T00:00:00',
    },
  ]);
  const onApply = vi.fn();
  render(
    <SavedSearches query="" filters={{}} onApply={onApply} />
  );
  fireEvent.click(await screen.findByRole('button', { name: 'Invoices' }));
  expect(onApply).toHaveBeenCalledWith('costco', {
    dateFrom: undefined,
    dateTo: undefined,
    fileType: 'application/pdf',
    sort: 'name',
    scope: 'all',
    confidenceQuery: undefined,
  });
});
