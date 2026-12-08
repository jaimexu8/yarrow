import api from './api';

export type DocumentHit = {
  regionId: string;
  pageNumber: number;
  cellId?: string | null;
};

type DocumentSearchMatch = {
  region_id: string;
  page_number: number;
  cell_id?: string | null;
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
    cellId: match.cell_id ?? null,
  }));
}

export function sameDocumentHit(
  left: Pick<DocumentHit, 'regionId' | 'cellId'>,
  right: Pick<DocumentHit, 'regionId' | 'cellId'>
): boolean {
  return (
    left.regionId === right.regionId &&
    (left.cellId ?? null) === (right.cellId ?? null)
  );
}
