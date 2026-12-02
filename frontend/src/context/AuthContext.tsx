'use client';

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { fetchMe, logoutRequest, type User } from '../lib/auth';

type AuthStatus = 'loading' | 'authenticated' | 'unauthenticated';

type AuthContextType = {
  user: User | null;
  /**
   * 'loading' until the stored token (if any) has been checked. Protected
   * pages wait for this before deciding to redirect, so a signed-in user is
   * never bounced to /login on refresh.
   */
  status: AuthStatus;
  isAuthenticated: boolean;
  /** Store the token and load the user it belongs to. */
  login: (token: string) => Promise<User>;
  /** End the session on the server, then locally, then go to /login. */
  logout: () => Promise<void>;
  /**
   * Forget the local session without contacting the server, for when the
   * server has already ended it (e.g. a password reset ends every session).
   */
  clearSession: () => void;
  /** Load the signed-in user again, e.g. after their name or email changed. */
  refreshUser: () => Promise<void>;
};

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export const AuthProvider = ({ children }: { children: React.ReactNode }) => {
  const [user, setUser] = useState<User | null>(null);
  const [status, setStatus] = useState<AuthStatus>('loading');
  // Bumped by every session change. A /me request only applies its result if
  // no newer change started meanwhile, so a slow check from page load can
  // never overwrite (or sign out) a sign-in that finished after it began.
  const generation = useRef(0);

  useEffect(() => {
    const gen = ++generation.current;
    const token = localStorage.getItem('token');
    if (!token) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- Mount-time session probe: no stored token means nothing to verify; status is known synchronously before any async work.
      setStatus('unauthenticated');
      return;
    }
    fetchMe()
      .then((me) => {
        if (gen !== generation.current) return;
        setUser(me);
        setStatus('authenticated');
      })
      .catch(() => {
        if (gen !== generation.current) return;
        localStorage.removeItem('token');
        setStatus('unauthenticated');
      });
  }, []);

  // Another tab signed in or out: this tab's user is no longer who the
  // stored token belongs to. Forget them at once, so nothing of theirs
  // stays on screen, then find out who is signed in now.
  useEffect(() => {
    function onStorage(event: StorageEvent) {
      if (event.key !== null && event.key !== 'token') return;
      const gen = ++generation.current;
      setUser(null);
      if (!localStorage.getItem('token')) {
        setStatus('unauthenticated');
        return;
      }
      setStatus('loading');
      fetchMe()
        .then((me) => {
          if (gen !== generation.current) return;
          setUser(me);
          setStatus('authenticated');
        })
        .catch(() => {
          if (gen !== generation.current) return;
          localStorage.removeItem('token');
          setStatus('unauthenticated');
        });
    }
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, []);

  const login = useCallback(async (token: string) => {
    const gen = ++generation.current;
    localStorage.setItem('token', token);
    try {
      const me = await fetchMe();
      if (gen === generation.current) {
        setUser(me);
        setStatus('authenticated');
      }
      return me;
    } catch (error) {
      if (gen === generation.current) {
        localStorage.removeItem('token');
        setUser(null);
        setStatus('unauthenticated');
      }
      throw error;
    }
  }, []);

  const logout = useCallback(async () => {
    generation.current += 1;
    // Ask the server to revoke this token first, while it is still stored and
    // sent with the request. Then clear it locally no matter what: if the
    // server can't be reached, the user must still be signed out here.
    try {
      await logoutRequest();
    } catch {
      // Already revoked, expired, or offline: nothing more to do.
    }
    localStorage.removeItem('token');
    setUser(null);
    setStatus('unauthenticated');
    // A full page load, not a client-side route change, so no user data
    // survives in memory anywhere in the app (AC 3).
    window.location.href = '/login';
  }, []);

  const clearSession = useCallback(() => {
    generation.current += 1;
    localStorage.removeItem('token');
    setUser(null);
    setStatus('unauthenticated');
  }, []);

  const refreshUser = useCallback(async () => {
    const gen = generation.current;
    const me = await fetchMe();
    // Ignore it if the session changed (logout, another sign-in) meanwhile.
    if (gen === generation.current) setUser(me);
  }, []);

  const value = useMemo(
    () => ({
      user,
      status,
      isAuthenticated: status === 'authenticated',
      login,
      logout,
      clearSession,
      refreshUser,
    }),
    [user, status, login, logout, clearSession, refreshUser]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (context === undefined) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
};
