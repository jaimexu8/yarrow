import { afterEach, expect, it, vi } from 'vitest';
import api from './api';
import { createNote, deleteNote, editNote, listNotes } from './notes';

vi.mock('./api', () => ({
  default: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
}));

afterEach(() => {
  vi.clearAllMocks();
});

it('lists notes for a document', async () => {
  vi.mocked(api.get).mockResolvedValue({ data: [] });
  await listNotes('doc-1');
  expect(api.get).toHaveBeenCalledWith('/api/v1/documents/doc-1/notes');
});

it('creates a note', async () => {
  const row = { id: 'n1', text: 'hello' };
  vi.mocked(api.post).mockResolvedValue({ data: row });
  await expect(createNote('doc-1', 'hello')).resolves.toEqual(row);
  expect(api.post).toHaveBeenCalledWith('/api/v1/documents/doc-1/notes', {
    text: 'hello',
  });
});

it('edits a note', async () => {
  const row = { id: 'n1', text: 'later' };
  vi.mocked(api.patch).mockResolvedValue({ data: row });
  await expect(editNote('doc-1', 'n1', 'later')).resolves.toEqual(row);
  expect(api.patch).toHaveBeenCalledWith('/api/v1/documents/doc-1/notes/n1', {
    text: 'later',
  });
});

it('deletes a note', async () => {
  vi.mocked(api.delete).mockResolvedValue({});
  await deleteNote('doc-1', 'n1');
  expect(api.delete).toHaveBeenCalledWith('/api/v1/documents/doc-1/notes/n1');
});
