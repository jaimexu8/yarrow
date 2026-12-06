import { afterEach, expect, it, vi } from 'vitest';
import api from './api';
import {
  createSavedSearch,
  deleteSavedSearch,
  fromApiFilters,
  listSavedSearches,
  renameSavedSearch,
} from './savedSearches';

vi.mock('./api', () => ({
  default: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
}));

afterEach(() => {
  vi.clearAllMocks();
});

it('lists saved searches', async () => {
  vi.mocked(api.get).mockResolvedValue({ data: [] });
  await listSavedSearches();
  expect(api.get).toHaveBeenCalledWith('/api/v1/saved-searches/');
});

it('saves the query and filters', async () => {
  const row = { id: 's1', name: 'Invoices', query: 'costco', filters: {} };
  vi.mocked(api.post).mockResolvedValue({ data: row });
  await createSavedSearch({
    name: 'Invoices',
    query: 'costco',
    filters: { fileType: 'application/pdf', sort: 'date' },
  });
  expect(api.post).toHaveBeenCalledWith('/api/v1/saved-searches/', {
    name: 'Invoices',
    query: 'costco',
    filters: { file_type: 'application/pdf', sort: 'date' },
  });
});

it('renames a saved search', async () => {
  vi.mocked(api.patch).mockResolvedValue({ data: { name: 'Receipts' } });
  await renameSavedSearch('s1', 'Receipts');
  expect(api.patch).toHaveBeenCalledWith('/api/v1/saved-searches/s1', {
    name: 'Receipts',
  });
});

it('deletes a saved search', async () => {
  vi.mocked(api.delete).mockResolvedValue({});
  await deleteSavedSearch('s1');
  expect(api.delete).toHaveBeenCalledWith('/api/v1/saved-searches/s1');
});

it('maps stored filters back onto the search form', () => {
  expect(
    fromApiFilters({
      date_from: '2026-01-01',
      file_type: 'application/pdf',
      sort: 'name',
      scope: 'tables',
    })
  ).toEqual({
    dateFrom: '2026-01-01',
    dateTo: undefined,
    fileType: 'application/pdf',
    sort: 'name',
    scope: 'tables',
    confidenceQuery: undefined,
  });
});
