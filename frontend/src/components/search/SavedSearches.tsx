'use client';

import { useEffect, useState, type FormEvent } from 'react';
import { Alert } from '@/components/ui/Alert';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { toApiError } from '@/lib/errors';
import {
  createSavedSearch,
  deleteSavedSearch,
  fromApiFilters,
  listSavedSearches,
  renameSavedSearch,
  type SavedSearch,
} from '@/lib/savedSearches';
import type { SearchFilters } from '@/lib/search';

export function SavedSearches({
  query,
  filters,
  onApply,
}: {
  query: string;
  filters: SearchFilters;
  onApply: (query: string, filters: SearchFilters) => void;
}) {
  const [items, setItems] = useState<SavedSearch[]>([]);
  const [name, setName] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState('');

  useEffect(() => {
    let current = true;
    listSavedSearches()
      .then((rows) => {
        if (current) setItems(rows);
      })
      .catch((err) => {
        if (current) setError(toApiError(err).message);
      });
    return () => {
      current = false;
    };
  }, []);

  async function onSave(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const created = await createSavedSearch({ name, query, filters });
      setItems((current) =>
        [...current, created].sort((a, b) => a.name.localeCompare(b.name))
      );
      setName('');
    } catch (err) {
      setError(toApiError(err).message);
    } finally {
      setSaving(false);
    }
  }

  async function onRename(item: SavedSearch) {
    setSaving(true);
    setError(null);
    try {
      const updated = await renameSavedSearch(item.id, renameValue);
      setItems((current) =>
        current
          .map((row) => (row.id === item.id ? updated : row))
          .sort((a, b) => a.name.localeCompare(b.name))
      );
      setRenamingId(null);
    } catch (err) {
      setError(toApiError(err).message);
    } finally {
      setSaving(false);
    }
  }

  async function onDelete(item: SavedSearch) {
    setError(null);
    try {
      await deleteSavedSearch(item.id);
      setItems((current) => current.filter((row) => row.id !== item.id));
    } catch (err) {
      setError(toApiError(err).message);
    }
  }

  return (
    <section className="space-y-3">
      <h2 className="text-lg font-semibold text-slate-900">Saved searches</h2>
      {error && <Alert>{error}</Alert>}
      <form
        onSubmit={onSave}
        className="flex flex-col gap-2 sm:flex-row sm:items-end"
      >
        <div className="min-w-0 flex-1">
          <Input
            id="saved-search-name"
            label="Save search as"
            value={name}
            onChange={(event) => setName(event.target.value)}
            maxLength={80}
            required
          />
        </div>
        <Button type="submit" loading={saving} className="sm:w-auto">
          Save search
        </Button>
      </form>
      {items.length === 0 ? (
        <p className="text-sm text-slate-600">No saved searches yet.</p>
      ) : (
        <ul className="divide-y divide-slate-200 rounded-xl border border-slate-200 bg-white">
          {items.map((item) => (
            <li key={item.id} className="px-4 py-3">
              {renamingId === item.id ? (
                <form
                  onSubmit={(event) => {
                    event.preventDefault();
                    void onRename(item);
                  }}
                  className="flex flex-col gap-2 sm:flex-row sm:items-end"
                >
                  <div className="min-w-0 flex-1">
                    <Input
                      id={`rename-${item.id}`}
                      label="New name"
                      value={renameValue}
                      onChange={(event) => setRenameValue(event.target.value)}
                      required
                    />
                  </div>
                  <Button type="submit" className="sm:w-auto">
                    Save name
                  </Button>
                </form>
              ) : (
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <button
                    type="button"
                    className="text-sm font-medium text-slate-900 underline-offset-4 hover:underline"
                    onClick={() =>
                      onApply(item.query, fromApiFilters(item.filters))
                    }
                  >
                    {item.name}
                  </button>
                  <div className="flex gap-2">
                    <Button
                      type="button"
                      variant="link"
                      className="text-sm"
                      onClick={() => {
                        setRenamingId(item.id);
                        setRenameValue(item.name);
                      }}
                    >
                      Rename
                    </Button>
                    <Button
                      type="button"
                      variant="link"
                      className="text-sm"
                      onClick={() => void onDelete(item)}
                    >
                      Delete
                    </Button>
                  </div>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
