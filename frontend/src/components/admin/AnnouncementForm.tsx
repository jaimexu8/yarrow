'use client';

import { useEffect, useState, type FormEvent } from 'react';
import { Alert } from '@/components/ui/Alert';
import { Button } from '@/components/ui/Button';
import {
  deleteAnnouncement,
  getCurrentAnnouncement,
  saveAnnouncement,
} from '@/lib/announcements';
import { toApiError } from '@/lib/errors';

export function AnnouncementForm() {
  const [message, setMessage] = useState('');
  const [hasCurrent, setHasCurrent] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  useEffect(() => {
    let current = true;
    getCurrentAnnouncement()
      .then((row) => {
        if (!current) return;
        setMessage(row?.message ?? '');
        setHasCurrent(row != null);
        setLoading(false);
      })
      .catch((err) => {
        if (!current) return;
        setError(toApiError(err).message);
        setLoading(false);
      });
    return () => {
      current = false;
    };
  }, []);

  async function onSave(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    setSuccess(null);
    try {
      const saved = await saveAnnouncement(message);
      setMessage(saved.message);
      setHasCurrent(true);
      setSuccess(
        'Announcement saved. It shows on the dashboard and in the document viewer.'
      );
    } catch (err) {
      setError(toApiError(err).message);
    } finally {
      setSaving(false);
    }
  }

  async function onRemove() {
    setSaving(true);
    setError(null);
    setSuccess(null);
    try {
      await deleteAnnouncement();
      setMessage('');
      setHasCurrent(false);
      setSuccess('Announcement removed.');
    } catch (err) {
      setError(toApiError(err).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="space-y-3">
      <h2 className="text-lg font-semibold text-slate-900">Announcement</h2>
      <p className="text-sm text-slate-600">
        Everyone sees this as a banner on their dashboard and in the document
        viewer.
      </p>
      {error && <Alert>{error}</Alert>}
      {success && <Alert tone="success">{success}</Alert>}
      {loading ? (
        <p className="text-sm text-slate-500">Loading announcement</p>
      ) : (
        <form onSubmit={onSave} className="space-y-3">
          <label htmlFor="announcement-message" className="sr-only">
            Announcement
          </label>
          <textarea
            id="announcement-message"
            value={message}
            onChange={(event) => setMessage(event.target.value)}
            maxLength={500}
            rows={3}
            required
            className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-slate-900 shadow-sm focus:border-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-200"
          />
          <div className="flex flex-wrap gap-2">
            <Button type="submit" loading={saving} className="sm:w-auto">
              {hasCurrent ? 'Save announcement' : 'Post announcement'}
            </Button>
            {hasCurrent && (
              <Button
                type="button"
                variant="secondary"
                className="sm:w-auto"
                onClick={onRemove}
                disabled={saving}
              >
                Remove
              </Button>
            )}
          </div>
        </form>
      )}
    </section>
  );
}
