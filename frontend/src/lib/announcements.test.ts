import { afterEach, expect, it, vi } from 'vitest';
import api from './api';
import {
  deleteAnnouncement,
  getCurrentAnnouncement,
  saveAnnouncement,
} from './announcements';

vi.mock('./api', () => ({
  default: { get: vi.fn(), put: vi.fn(), delete: vi.fn() },
}));

afterEach(() => {
  vi.clearAllMocks();
});

it('loads the current announcement', async () => {
  const row = { id: 'a1', message: 'Hello' };
  vi.mocked(api.get).mockResolvedValue({ data: row });
  await expect(getCurrentAnnouncement()).resolves.toEqual(row);
  expect(api.get).toHaveBeenCalledWith('/api/v1/announcements/current');
});

it('saves the announcement', async () => {
  const row = { id: 'a1', message: 'Hello' };
  vi.mocked(api.put).mockResolvedValue({ data: row });
  await expect(saveAnnouncement('Hello')).resolves.toEqual(row);
  expect(api.put).toHaveBeenCalledWith('/api/v1/announcements/current', {
    message: 'Hello',
  });
});

it('removes the announcement', async () => {
  vi.mocked(api.delete).mockResolvedValue({});
  await deleteAnnouncement();
  expect(api.delete).toHaveBeenCalledWith('/api/v1/announcements/current');
});
