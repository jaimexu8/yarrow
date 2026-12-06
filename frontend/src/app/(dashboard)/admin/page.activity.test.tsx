import { afterEach, beforeAll, expect, it, vi } from 'vitest';
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import type { AdminAccount, AdminAction, AdminStats } from '@/lib/admin';

vi.mock('@/context/AuthContext', () => ({
  useAuth: () => ({ user: { id: 'admin-1', is_admin: true } }),
}));

vi.mock('@/components/admin/SystemStatusPanel', () => ({
  SystemStatusPanel: () => <section aria-label="System status" />,
}));

vi.mock('@/lib/admin', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/admin')>();
  return {
    ...actual,
    getAdminStats: vi.fn(),
    listAccounts: vi.fn(),
    listAdminJobs: vi.fn(),
    listAdminActions: vi.fn(),
    deleteAdminAccount: vi.fn(),
    setAccountStatus: vi.fn(),
  };
});

import AdminPage from './page';
import {
  getAdminStats,
  listAccounts,
  listAdminActions,
  listAdminJobs,
} from '@/lib/admin';

beforeAll(() => {
  HTMLDialogElement.prototype.showModal = vi.fn(function (
    this: HTMLDialogElement
  ) {
    this.open = true;
  });
  HTMLDialogElement.prototype.close = vi.fn(function (this: HTMLDialogElement) {
    this.open = false;
  });
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

const STATS: AdminStats = {
  user_count: 2,
  document_count: 0,
  storage_used_bytes: 0,
  jobs_by_status: {
    queued: 0,
    processing: 0,
    completed: 0,
    failed: 0,
    canceled: 0,
  },
};

const ACCOUNTS: AdminAccount[] = [
  {
    id: 'admin-1',
    name: 'Aagam',
    email: 'admin@example.com',
    created_at: '2026-01-01T00:00:00',
    is_admin: true,
    document_count: 0,
    is_active: true,
  },
];

const LOG: AdminAction[] = [
  {
    id: 'act-2',
    admin_id: 'admin-1',
    admin_email: 'admin@example.com',
    admin_name: 'Aagam',
    action: 'delete',
    target_account_id: null,
    target_email: 'pat@example.com',
    target_name: 'Pat Lee',
    created_at: '2026-01-03T00:00:00',
  },
  {
    id: 'act-1',
    admin_id: 'admin-1',
    admin_email: 'admin@example.com',
    admin_name: 'Aagam',
    action: 'disable',
    target_account_id: 'user-2',
    target_email: 'pat@example.com',
    target_name: 'Pat Lee',
    created_at: '2026-01-02T00:00:00',
  },
];

it('shows the admin action log on the Activity tab (NFR-22)', async () => {
  vi.mocked(getAdminStats).mockResolvedValue(STATS);
  vi.mocked(listAccounts).mockResolvedValue(ACCOUNTS);
  vi.mocked(listAdminJobs).mockResolvedValue([]);
  vi.mocked(listAdminActions).mockResolvedValue(LOG);

  render(<AdminPage />);
  await waitFor(() => {
    expect(screen.getByRole('heading', { name: 'Jobs' })).toBeTruthy();
  });

  fireEvent.click(screen.getByRole('tab', { name: 'Activity' }));
  await waitFor(() => {
    expect(listAdminActions).toHaveBeenCalled();
  });
  expect(await screen.findByText('Deleted')).toBeTruthy();
  expect(screen.getByText('Disabled')).toBeTruthy();
  expect(screen.getAllByText('Pat Lee').length).toBeGreaterThan(0);
});

it('shows an empty state when nothing has been logged', async () => {
  vi.mocked(getAdminStats).mockResolvedValue(STATS);
  vi.mocked(listAccounts).mockResolvedValue(ACCOUNTS);
  vi.mocked(listAdminJobs).mockResolvedValue([]);
  vi.mocked(listAdminActions).mockResolvedValue([]);

  render(<AdminPage />);
  await waitFor(() => {
    expect(screen.getByRole('heading', { name: 'Jobs' })).toBeTruthy();
  });
  fireEvent.click(screen.getByRole('tab', { name: 'Activity' }));
  expect(await screen.findByText('No admin actions yet.')).toBeTruthy();
});
