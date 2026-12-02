/** US-114: Upload History is reachable from the sidebar. */
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { SidebarNav } from './SidebarNav';

const nav = vi.hoisted(() => ({ pathname: '/dashboard' }));

vi.mock('next/navigation', () => ({
  usePathname: () => nav.pathname,
}));

vi.mock('@/context/AuthContext', () => ({
  useAuth: () => ({ user: { is_admin: false } }),
}));

afterEach(() => {
  cleanup();
  nav.pathname = '/dashboard';
});

it('links to Upload History', () => {
  render(<SidebarNav />);
  const link = screen.getByRole('link', { name: 'Upload History' });
  expect(link.getAttribute('href')).toBe('/history');
  expect(link.getAttribute('aria-current')).toBe(null);
});

it('highlights Upload History on the list and on a batch page', () => {
  nav.pathname = '/history';
  const { rerender } = render(<SidebarNav />);
  const current = () =>
    screen
      .getByRole('link', { name: 'Upload History' })
      .getAttribute('aria-current');
  expect(current()).toBe('page');

  nav.pathname = '/history/batch-1';
  rerender(<SidebarNav />);
  expect(current()).toBe('page');
  expect(
    screen.getByRole('link', { name: 'Upload' }).getAttribute('aria-current')
  ).toBe(null);
});
