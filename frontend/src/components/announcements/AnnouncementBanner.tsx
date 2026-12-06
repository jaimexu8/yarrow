'use client';

import { useEffect, useState } from 'react';
import { Alert } from '@/components/ui/Alert';
import {
  getCurrentAnnouncement,
  type Announcement,
} from '@/lib/announcements';

export function AnnouncementBanner() {
  const [announcement, setAnnouncement] = useState<Announcement | null>(null);

  useEffect(() => {
    let current = true;
    getCurrentAnnouncement()
      .then((row) => {
        if (current) setAnnouncement(row);
      })
      .catch(() => {});
    return () => {
      current = false;
    };
  }, []);

  if (!announcement) return null;
  return (
    <Alert tone="info" className="text-slate-800">
      {announcement.message}
    </Alert>
  );
}
