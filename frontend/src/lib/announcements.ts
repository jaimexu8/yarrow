import api from './api';

export type Announcement = {
  id: string;
  message: string;
  author_id: string | null;
  author_name: string | null;
  created_at: string | null;
  updated_at: string | null;
};

export async function getCurrentAnnouncement(): Promise<Announcement | null> {
  const res = await api.get<Announcement | null>(
    '/api/v1/announcements/current'
  );
  return res.data ?? null;
}

export async function saveAnnouncement(
  message: string
): Promise<Announcement> {
  const res = await api.put<Announcement>('/api/v1/announcements/current', {
    message,
  });
  return res.data;
}

export async function deleteAnnouncement(): Promise<void> {
  await api.delete('/api/v1/announcements/current');
}
