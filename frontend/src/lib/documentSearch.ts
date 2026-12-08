import api from './api';

export type DocumentHit = {
  regionId: string;
  pageNumber: number;
};

type DocumentSearchMatch = {
  region_id: string;
  page_number: number;
};

type DocumentSearchResponse = {
  matches: DocumentSearchMatch[];
  pages: number[];
};

/** Hits in reading order from the document-scoped search endpoint (US-94). */
export async function findInDocument(
  documentId: string,
  rawQuery: string
): Promise<DocumentHit[]> {
  const term = rawQuery.trim();
  if (!term) return [];

  const res = await api.get<DocumentSearchResponse>(
    `/api/v1/documents/${documentId}/search`,
    { params: { q: term } }
  );
  return res.data.matches.map((match) => ({
    regionId: match.region_id,
    pageNumber: match.page_number,
  }));
}
