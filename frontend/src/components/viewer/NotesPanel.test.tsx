import { afterEach, expect, it, vi } from 'vitest';
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { createNote, listNotes } from '@/lib/notes';
import { NotesPanel } from './NotesPanel';

vi.mock('@/lib/notes', () => ({
  listNotes: vi.fn(),
  createNote: vi.fn(),
  editNote: vi.fn(),
  deleteNote: vi.fn(),
}));

vi.mock('@/context/AuthContext', () => ({
  useAuth: () => ({ user: { id: 'me' } }),
}));

vi.mock('./ViewerContext', () => ({
  useViewer: () => ({
    document: { id: 'doc-1', owner_id: 'me' },
  }),
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it('adds a note to the panel (US-110)', async () => {
  vi.mocked(listNotes).mockResolvedValue([]);
  vi.mocked(createNote).mockResolvedValue({
    id: 'n1',
    document_id: 'doc-1',
    author_id: 'me',
    author_name: 'Aagam',
    text: 'vendor is Costco',
    created_at: '2026-01-01T00:00:00',
    updated_at: null,
  });
  render(<NotesPanel />);
  const box = await screen.findByLabelText('Add a note');
  fireEvent.change(box, { target: { value: 'vendor is Costco' } });
  fireEvent.click(screen.getByRole('button', { name: 'Add note' }));
  await waitFor(() => {
    expect(createNote).toHaveBeenCalledWith('doc-1', 'vendor is Costco');
  });
  expect(await screen.findByText('vendor is Costco')).toBeTruthy();
});
