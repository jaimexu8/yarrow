import { afterEach, expect, it, vi } from 'vitest';
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import {
  deleteAnnouncement,
  getCurrentAnnouncement,
  saveAnnouncement,
} from '@/lib/announcements';
import { AnnouncementForm } from './AnnouncementForm';

vi.mock('@/lib/announcements', () => ({
  getCurrentAnnouncement: vi.fn(),
  saveAnnouncement: vi.fn(),
  deleteAnnouncement: vi.fn(),
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it('posts a new announcement (US-108)', async () => {
  vi.mocked(getCurrentAnnouncement).mockResolvedValue(null);
  vi.mocked(saveAnnouncement).mockResolvedValue({
    id: 'a1',
    message: 'Hello',
    author_id: 'admin-1',
    author_name: 'Aagam',
    created_at: '2026-01-01T00:00:00',
    updated_at: null,
  });
  render(<AnnouncementForm />);
  const box = await screen.findByLabelText('Announcement');
  fireEvent.change(box, { target: { value: 'Hello' } });
  fireEvent.click(screen.getByRole('button', { name: 'Post announcement' }));
  await waitFor(() => {
    expect(saveAnnouncement).toHaveBeenCalledWith('Hello');
  });
  expect(
    await screen.findByText(
      'Announcement saved. It shows on the dashboard and in the document viewer.'
    )
  ).toBeTruthy();
});

it('removes the current announcement', async () => {
  vi.mocked(getCurrentAnnouncement).mockResolvedValue({
    id: 'a1',
    message: 'Hello',
    author_id: 'admin-1',
    author_name: 'Aagam',
    created_at: '2026-01-01T00:00:00',
    updated_at: null,
  });
  vi.mocked(deleteAnnouncement).mockResolvedValue();
  render(<AnnouncementForm />);
  fireEvent.click(await screen.findByRole('button', { name: 'Remove' }));
  await waitFor(() => {
    expect(deleteAnnouncement).toHaveBeenCalled();
  });
});
