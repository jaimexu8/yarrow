'use client';

import { useEffect, useState, type FormEvent } from 'react';
import { Alert } from '@/components/ui/Alert';
import { Button } from '@/components/ui/Button';
import { useAuth } from '@/context/AuthContext';
import { toApiError } from '@/lib/errors';
import {
  createNote,
  deleteNote,
  editNote,
  listNotes,
  type DocumentNote,
} from '@/lib/notes';
import { useViewer } from './ViewerContext';

export function NotesPanel() {
  const { document } = useViewer();
  const { user } = useAuth();
  const canEdit = user?.id === document.owner_id;
  const [notes, setNotes] = useState<DocumentNote[]>([]);
  const [draft, setDraft] = useState('');
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editText, setEditText] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let current = true;
    listNotes(document.id)
      .then((rows) => {
        if (current) setNotes(rows);
      })
      .catch((err) => {
        if (current) setError(toApiError(err).message);
      });
    return () => {
      current = false;
    };
  }, [document.id]);

  async function onAdd(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const created = await createNote(document.id, draft);
      setNotes((current) => [...current, created]);
      setDraft('');
    } catch (err) {
      setError(toApiError(err).message);
    } finally {
      setSaving(false);
    }
  }

  async function onSaveEdit(note: DocumentNote) {
    setSaving(true);
    setError(null);
    try {
      const updated = await editNote(document.id, note.id, editText);
      setNotes((current) =>
        current.map((item) => (item.id === note.id ? updated : item))
      );
      setEditingId(null);
    } catch (err) {
      setError(toApiError(err).message);
    } finally {
      setSaving(false);
    }
  }

  async function onDelete(note: DocumentNote) {
    setSaving(true);
    setError(null);
    try {
      await deleteNote(document.id, note.id);
      setNotes((current) => current.filter((item) => item.id !== note.id));
    } catch (err) {
      setError(toApiError(err).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="max-h-[40%] shrink-0 overflow-y-auto border-t border-slate-200 bg-white p-4">
      <h2 className="text-sm font-semibold text-slate-900">Notes</h2>
      {error && (
        <Alert className="mt-2" tone="error">
          {error}
        </Alert>
      )}
      <ul className="mt-3 space-y-3">
        {notes.map((note) => (
          <li key={note.id} className="rounded-lg border border-slate-200 p-3">
            {editingId === note.id ? (
              <form
                onSubmit={(event) => {
                  event.preventDefault();
                  void onSaveEdit(note);
                }}
                className="space-y-2"
              >
                <label htmlFor={`note-${note.id}`} className="sr-only">
                  Edit note
                </label>
                <textarea
                  id={`note-${note.id}`}
                  value={editText}
                  onChange={(event) => setEditText(event.target.value)}
                  rows={3}
                  required
                  className="block w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
                <div className="flex gap-2">
                  <Button type="submit" loading={saving} className="sm:w-auto">
                    Save
                  </Button>
                  <Button
                    type="button"
                    variant="secondary"
                    className="sm:w-auto"
                    onClick={() => setEditingId(null)}
                  >
                    Cancel
                  </Button>
                </div>
              </form>
            ) : (
              <>
                <p className="whitespace-pre-wrap text-sm text-slate-800">
                  {note.text}
                </p>
                {canEdit && (
                  <div className="mt-2 flex gap-2">
                    <Button
                      type="button"
                      variant="link"
                      className="text-sm"
                      onClick={() => {
                        setEditingId(note.id);
                        setEditText(note.text);
                      }}
                    >
                      Edit
                    </Button>
                    <Button
                      type="button"
                      variant="link"
                      className="text-sm"
                      onClick={() => void onDelete(note)}
                    >
                      Delete
                    </Button>
                  </div>
                )}
              </>
            )}
          </li>
        ))}
      </ul>
      {canEdit && (
        <form onSubmit={onAdd} className="mt-3 space-y-2">
          <label htmlFor="new-note" className="sr-only">
            Add a note
          </label>
          <textarea
            id="new-note"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            rows={3}
            required
            placeholder="Add a note"
            className="block w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
          <Button type="submit" loading={saving} className="sm:w-auto">
            Add note
          </Button>
        </form>
      )}
    </section>
  );
}
