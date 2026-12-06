import api from './api';
import type { SearchFilters } from './search';

export type SavedSearch = {
  id: string;
  name: string;
  query: string;
  filters: {
    date_from?: string;
    date_to?: string;
    file_type?: string;
    sort?: string;
    scope?: string;
    confidence_query?: string;
  };
  created_at: string | null;
};

export type SavedSearchInput = {
  name: string;
  query: string;
  filters: SearchFilters;
};

function toApiFilters(filters: SearchFilters): SavedSearch['filters'] {
  return {
    ...(filters.dateFrom ? { date_from: filters.dateFrom } : {}),
    ...(filters.dateTo ? { date_to: filters.dateTo } : {}),
    ...(filters.fileType ? { file_type: filters.fileType } : {}),
    ...(filters.sort ? { sort: filters.sort } : {}),
    ...(filters.scope ? { scope: filters.scope } : {}),
    ...(filters.confidenceQuery
      ? { confidence_query: filters.confidenceQuery }
      : {}),
  };
}

export function fromApiFilters(filters: SavedSearch['filters']): SearchFilters {
  return {
    dateFrom: filters.date_from,
    dateTo: filters.date_to,
    fileType: filters.file_type,
    sort: filters.sort === 'name' ? 'name' : 'date',
    scope:
      filters.scope === 'text' || filters.scope === 'tables'
        ? filters.scope
        : 'all',
    confidenceQuery: filters.confidence_query,
  };
}

export async function listSavedSearches(): Promise<SavedSearch[]> {
  const res = await api.get<SavedSearch[]>('/api/v1/saved-searches/');
  return res.data;
}

export async function createSavedSearch(
  input: SavedSearchInput
): Promise<SavedSearch> {
  const res = await api.post<SavedSearch>('/api/v1/saved-searches/', {
    name: input.name,
    query: input.query,
    filters: toApiFilters(input.filters),
  });
  return res.data;
}

export async function renameSavedSearch(
  id: string,
  name: string
): Promise<SavedSearch> {
  const res = await api.patch<SavedSearch>(`/api/v1/saved-searches/${id}`, {
    name,
  });
  return res.data;
}

export async function deleteSavedSearch(id: string): Promise<void> {
  await api.delete(`/api/v1/saved-searches/${id}`);
}
