'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { listRecentDocuments, type DocumentSummary } from '@/lib/documents';

export function RecentlyViewed() {
  const [documents, setDocuments] = useState<DocumentSummary[] | null>(null);

  useEffect(() => {
    let current = true;
    listRecentDocuments()
      .then((rows) => {
        if (current) setDocuments(rows);
      })
      .catch(() => {
        if (current) setDocuments([]);
      });
    return () => {
      current = false;
    };
  }, []);

  if (!documents || documents.length === 0) return null;

  return (
    <section className="space-y-3">
      <h2 className="text-lg font-semibold text-slate-900">Recently viewed</h2>
      <ul className="divide-y divide-slate-200 rounded-xl border border-slate-200 bg-white">
        {documents.map((doc) => (
          <li key={doc.id}>
            <Link
              href={`/documents/${doc.id}`}
              className="block truncate px-4 py-2.5 text-sm font-medium text-slate-900 hover:bg-slate-50"
            >
              {doc.filename}
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
