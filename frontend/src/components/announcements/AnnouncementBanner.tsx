'use client';

import { useEffect, useState } from 'react';
import { Megaphone } from 'lucide-react';
import { Alert } from '@/components/ui/Alert';
import { cn } from '@/lib/cn';
import { getCurrentAnnouncement, type Announcement } from '@/lib/announcements';

export function AnnouncementBanner({ className }: { className?: string }) {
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
    <Alert tone="info" className={cn('text-slate-800', className)}>
      <div className="flex gap-2.5">
        <Megaphone aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
        <div className="min-w-0">
          <p className="text-sm font-semibold text-slate-900">Announcement</p>
          <p className="mt-0.5">{announcement.message}</p>
        </div>
      </div>
    </Alert>
  );
}
