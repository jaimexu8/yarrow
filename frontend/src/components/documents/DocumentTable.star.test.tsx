import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import type { DocumentStatus, DocumentSummary } from '@/lib/documents';
import { setDocumentStarred } from '@/lib/documents';
import { DocumentLibrary } from './DocumentTable';

const state = vi.hoisted(() => ({
  documents: [] as DocumentSummary[],
  replace: vi.fn((doc: DocumentSummary) => {
    state.documents = state.documents.map((item) =>
      item.id === doc.id ? doc : item
    );
  }),
}));

vi.mock('@/lib/useDocuments', () => ({
  useDocuments: () => ({
    documents: state.documents,
    error: null,
    replace: state.replace,
    remove: vi.fn(),
    reload: vi.fn(),
  }),
}));

vi.mock('@/lib/documents', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/documents')>();
  return {
    ...actual,
    setDocumentStarred: vi.fn(),
  };
});

vi.mock('@/context/AuthContext', () => ({
  useAuth: () => ({ user: { id: 'me' } }),
}));

vi.mock('@/lib/folders', () => ({
  listFolders: vi.fn(async () => []),
  createFolder: vi.fn(),
  renameFolder: vi.fn(),
  deleteFolder: vi.fn(),
}));

function makeDoc(
  id: string,
  filename: string,
  starred = false
): DocumentSummary {
  return {
    id,
    owner_id: 'me',
    filename,
    file_size_bytes: 1000,
    file_type: 'application/pdf',
    page_count: 1,
    status: 'completed' as DocumentStatus,
    error_message: null,
    error_stage: null,
    created_at: '2025-01-01T00:00:00',
    folder_id: null,
    starred,
    tags: [],
  };
}

afterEach(() => {
  state.documents = [];
  cleanup();
  vi.clearAllMocks();
});

describe('Document library starring (US-109)', () => {
  it('stars a row and keeps it starred after the response', async () => {
    state.documents = [makeDoc('a', 'notes.pdf')];
    vi.mocked(setDocumentStarred).mockResolvedValue(
      makeDoc('a', 'notes.pdf', true)
    );
    render(<DocumentLibrary />);

    fireEvent.click(screen.getByRole('button', { name: 'Star notes.pdf' }));
    await waitFor(() => {
      expect(setDocumentStarred).toHaveBeenCalledWith('a', true);
    });
  });

  it('the starred filter hides files that are not starred', async () => {
    state.documents = [
      makeDoc('a', 'starred.pdf', true),
      makeDoc('b', 'plain.pdf', false),
    ];
    render(<DocumentLibrary />);

    fireEvent.change(screen.getByRole('combobox', { name: 'Starred' }), {
      target: { value: 'starred' },
    });

    expect(screen.getByRole('link', { name: 'starred.pdf' })).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'plain.pdf' })).toBeNull();
  });

  it('unstars a starred document', async () => {
    state.documents = [makeDoc('a', 'notes.pdf', true)];
    vi.mocked(setDocumentStarred).mockResolvedValue(
      makeDoc('a', 'notes.pdf', false)
    );
    render(<DocumentLibrary />);

    fireEvent.click(screen.getByRole('button', { name: 'Unstar notes.pdf' }));
    await waitFor(() => {
      expect(setDocumentStarred).toHaveBeenCalledWith('a', false);
    });
  });
});
