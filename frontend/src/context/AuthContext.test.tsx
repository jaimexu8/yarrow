/** The signed-in user follows sign-in and sign-out from another tab. */
import { afterEach, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen } from '@testing-library/react';
import { fetchMe, type User } from '@/lib/auth';
import { AuthProvider, useAuth } from './AuthContext';

vi.mock('@/lib/auth', () => ({
  fetchMe: vi.fn(),
  logoutRequest: vi.fn(),
}));

function Who() {
  const { user, status } = useAuth();
  return (
    <p>
      {status}:{user?.email ?? 'nobody'}
    </p>
  );
}

function person(email: string): User {
  return { id: email, email } as User;
}

function changeTokenElsewhere(token: string | null) {
  if (token === null) localStorage.removeItem('token');
  else localStorage.setItem('token', token);
  act(() => {
    window.dispatchEvent(new StorageEvent('storage', { key: 'token' }));
  });
}

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.mocked(fetchMe).mockReset();
});

it('forgets the user at once and loads the account that signed in elsewhere', async () => {
  localStorage.setItem('token', 'alice');
  vi.mocked(fetchMe).mockResolvedValueOnce(person('alice@example.com'));
  let finish: (user: User) => void = () => {};
  vi.mocked(fetchMe).mockImplementationOnce(
    () => new Promise<User>((resolve) => (finish = resolve))
  );
  render(
    <AuthProvider>
      <Who />
    </AuthProvider>
  );
  expect(
    await screen.findByText('authenticated:alice@example.com')
  ).toBeTruthy();

  changeTokenElsewhere('bob');

  // Alice is gone before Bob's profile has even arrived.
  expect(screen.getByText('loading:nobody')).toBeTruthy();
  await act(async () => finish(person('bob@example.com')));
  expect(screen.getByText('authenticated:bob@example.com')).toBeTruthy();
});

it('signs this tab out when another tab signs out', async () => {
  localStorage.setItem('token', 'alice');
  vi.mocked(fetchMe).mockResolvedValueOnce(person('alice@example.com'));
  render(
    <AuthProvider>
      <Who />
    </AuthProvider>
  );
  expect(
    await screen.findByText('authenticated:alice@example.com')
  ).toBeTruthy();

  changeTokenElsewhere(null);

  expect(screen.getByText('unauthenticated:nobody')).toBeTruthy();
  expect(fetchMe).toHaveBeenCalledTimes(1);
});

it('ignores changes to other stored values', async () => {
  localStorage.setItem('token', 'alice');
  vi.mocked(fetchMe).mockResolvedValueOnce(person('alice@example.com'));
  render(
    <AuthProvider>
      <Who />
    </AuthProvider>
  );
  expect(
    await screen.findByText('authenticated:alice@example.com')
  ).toBeTruthy();

  act(() => {
    window.dispatchEvent(new StorageEvent('storage', { key: 'theme' }));
  });

  expect(screen.getByText('authenticated:alice@example.com')).toBeTruthy();
});
