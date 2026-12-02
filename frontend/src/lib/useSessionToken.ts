'use client';

import { useSyncExternalStore } from 'react';

function subscribe(onChange: () => void) {
  // "storage" fires in this tab when another tab signs in or out.
  const onStorage = (event: StorageEvent) => {
    if (event.key === null || event.key === 'token') onChange();
  };
  window.addEventListener('storage', onStorage);
  return () => window.removeEventListener('storage', onStorage);
}

function read(): string | null {
  try {
    return localStorage.getItem('token');
  } catch {
    return null;
  }
}

/**
 * The stored session token, kept current when another tab signs in or out.
 *
 * Data read for one session must never be shown or extended under another.
 * A hook that holds a user's data keys it by this value: when it changes,
 * what was loaded is dropped and any request still in flight is ignored.
 */
export function useSessionToken(): string | null {
  return useSyncExternalStore(subscribe, read, () => null);
}
