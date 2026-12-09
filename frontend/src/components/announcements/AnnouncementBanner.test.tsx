import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import { getCurrentAnnouncement } from '@/lib/announcements';
import { AnnouncementBanner } from './AnnouncementBanner';

vi.mock('@/lib/announcements', () => ({
  getCurrentAnnouncement: vi.fn(),
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it('shows the current announcement (US-108)', async () => {
  vi.mocked(getCurrentAnnouncement).mockResolvedValue({
    id: 'a1',
    message: 'Office closed Friday',
    author_id: 'admin-1',
    author_name: 'Aagam',
    created_at: '2026-01-01T00:00:00',
    updated_at: null,
  });
  render(<AnnouncementBanner />);
  expect(await screen.findByText('Announcement')).toBeTruthy();
  expect(await screen.findByText('Office closed Friday')).toBeTruthy();
});

it('shows nothing when there is no announcement', async () => {
  vi.mocked(getCurrentAnnouncement).mockResolvedValue(null);
  const { container } = render(<AnnouncementBanner />);
  await waitFor(() => {
    expect(getCurrentAnnouncement).toHaveBeenCalled();
  });
  expect(container.textContent).toBe('');
});
