import api from './api';

export type DocumentNote = {
  id: string;
  document_id: string;
  author_id: string | null;
  author_name: string | null;
  text: string;
  created_at: string | null;
  updated_at: string | null;
};

export async function listNotes(documentId: string): Promise<DocumentNote[]> {
  const res = await api.get<DocumentNote[]>(
    `/api/v1/documents/${documentId}/notes`
  );
  return res.data;
}

export async function createNote(
  documentId: string,
  text: string
): Promise<DocumentNote> {
  const res = await api.post<DocumentNote>(
    `/api/v1/documents/${documentId}/notes`,
    { text }
  );
  return res.data;
}

export async function editNote(
  documentId: string,
  noteId: string,
  text: string
): Promise<DocumentNote> {
  const res = await api.patch<DocumentNote>(
    `/api/v1/documents/${documentId}/notes/${noteId}`,
    { text }
  );
  return res.data;
}

export async function deleteNote(
  documentId: string,
  noteId: string
): Promise<void> {
  await api.delete(`/api/v1/documents/${documentId}/notes/${noteId}`);
}
