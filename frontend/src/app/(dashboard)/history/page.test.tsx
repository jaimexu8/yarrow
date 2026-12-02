/** US-114: Upload History lists previous batches, or says there are none. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import {
  formatUploadDate,
  type BatchList,
  type BatchSummary,
} from '@/lib/documents';
import { BATCH_POLL_INTERVAL_MS } from '@/lib/useBatchDocuments';
import UploadHistoryPage from './page';

vi.mock('@/lib/documents', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/documents')>();
  return { ...actual, listBatches: vi.fn() };
});

import { listBatches } from '@/lib/documents';

function batch(overrides: Partial<BatchSummary> = {}): BatchSummary {
  return {
    batch_id: 'batch-1',
    total: 3,
    queued: 0,
    processing: 0,
    completed: 3,
    failed: 0,
    canceled: 0,
    created_at: '2026-11-20T15:30:00',
    completed_at: '2026-11-20T15:32:00',
    sealed: true,
    ...overrides,
  };
}

function page(
  batches: BatchSummary[],
  total = batches.length,
  next_cursor: string | null = null
): BatchList {
  return { batches, total, limit: 20, next_cursor };
}

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  // Reset, not clear: a test's leftover mockResolvedValueOnce must not leak.
  vi.mocked(listBatches).mockReset();
});

/** Let pending promises settle, then move the clock forward. */
async function tick(ms = 0) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

describe('Upload History with previous batches (criterion 1)', () => {
  it('lists each batch with its upload date, file count and summary', async () => {
    const finished = batch();
    const running = batch({
      batch_id: 'batch-2',
      total: 5,
      queued: 1,
      processing: 1,
      completed: 2,
      failed: 1,
      created_at: '2026-11-22T09:05:00',
      completed_at: null,
    });
    vi.mocked(listBatches).mockResolvedValue(page([running, finished]));

    render(<UploadHistoryPage />);

    const rows = (await screen.findAllByRole('row')).slice(1);
    expect(rows).toHaveLength(2);

    const first = within(rows[0]);
    expect(
      first.getByText(formatUploadDate('2026-11-22T09:05:00'))
    ).toBeTruthy();
    expect(first.getByText('5 files')).toBeTruthy();
    expect(first.getAllByText('3 of 5 processed, 1 failed')).not.toHaveLength(
      0
    );
    expect(first.getByText('Processing')).toBeTruthy();
    expect(first.getByText('Failed')).toBeTruthy();

    const second = within(rows[1]);
    expect(
      second.getByText(formatUploadDate('2026-11-20T15:30:00'))
    ).toBeTruthy();
    expect(second.getByText('3 files')).toBeTruthy();
    expect(second.getAllByText('All 3 files finished')).not.toHaveLength(0);
  });

  it('links each batch to its detail page', async () => {
    vi.mocked(listBatches).mockResolvedValue(
      page([batch(), batch({ batch_id: 'batch-2' })])
    );

    render(<UploadHistoryPage />);

    const links = await screen.findAllByRole('link');
    expect(links.map((link) => link.getAttribute('href'))).toEqual([
      '/history/batch-1',
      '/history/batch-2',
    ]);
  });

  it('says "1 file" for a single-file batch', async () => {
    vi.mocked(listBatches).mockResolvedValue(
      page([batch({ total: 1, completed: 1 })])
    );
    render(<UploadHistoryPage />);
    expect(await screen.findByText('1 file')).toBeTruthy();
  });

  it('loads older batches on request and then hides the button', async () => {
    vi.mocked(listBatches)
      .mockResolvedValueOnce(page([batch()], 2, 'cursor-1'))
      .mockResolvedValueOnce(page([batch({ batch_id: 'batch-0' })], 2))
      // Loading more is followed by one read of everything now on screen.
      .mockResolvedValue(page([batch(), batch({ batch_id: 'batch-0' })], 2));

    render(<UploadHistoryPage />);

    expect(await screen.findByText('Showing 1 of 2 uploads')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Show older uploads' }));

    await waitFor(() => expect(screen.getAllByRole('row')).toHaveLength(3));
    expect(listBatches).toHaveBeenCalledWith({ before: 'cursor-1' });
    expect(screen.queryByRole('button', { name: 'Show older uploads' })).toBe(
      null
    );
  });
});

describe('Upload History with no uploads (criterion 4)', () => {
  it('shows a helpful empty state with a way to start uploading', async () => {
    vi.mocked(listBatches).mockResolvedValue(page([]));

    render(<UploadHistoryPage />);

    expect(await screen.findByText('No uploads yet')).toBeTruthy();
    expect(screen.getByText(/the batch is listed here/)).toBeTruthy();
    expect(
      screen.getByRole('link', { name: 'Upload files' }).getAttribute('href')
    ).toBe('/upload');
    expect(screen.queryByRole('table')).toBe(null);
  });
});

describe('Upload History when the server cannot be read', () => {
  it('shows the error instead of an empty state', async () => {
    vi.mocked(listBatches).mockRejectedValue(new Error('boom'));

    render(<UploadHistoryPage />);

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain("Couldn't load your uploads");
    expect(screen.queryByText('No uploads yet')).toBe(null);
    expect(screen.queryByRole('table')).toBe(null);
  });

  it('reloads the list when "Try again" is pressed', async () => {
    vi.mocked(listBatches)
      .mockRejectedValueOnce(new Error('boom'))
      .mockResolvedValue(page([batch()]));

    render(<UploadHistoryPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Try again' }));

    expect(await screen.findByText('3 files')).toBeTruthy();
    expect(listBatches).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole('alert')).toBe(null);
    expect(screen.queryByRole('button', { name: 'Try again' })).toBe(null);
  });

  it('shows the error again when "Try again" fails too', async () => {
    vi.mocked(listBatches).mockRejectedValue(new Error('boom'));

    render(<UploadHistoryPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Try again' }));

    await waitFor(() => expect(listBatches).toHaveBeenCalledTimes(2));
    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy();
  });
});

describe('Upload History while a batch is still processing', () => {
  const running = () =>
    batch({ queued: 1, processing: 1, completed: 1, completed_at: null });

  it('re-reads the list and updates the summary without a reload', async () => {
    vi.useFakeTimers();
    vi.mocked(listBatches)
      .mockResolvedValueOnce(page([running()]))
      .mockResolvedValue(page([batch()]));

    render(<UploadHistoryPage />);
    await tick();
    expect(screen.getAllByText('1 of 3 processed')).not.toHaveLength(0);

    await tick(BATCH_POLL_INTERVAL_MS);

    expect(listBatches).toHaveBeenCalledTimes(2);
    expect(screen.getAllByText('All 3 files finished')).not.toHaveLength(0);
    expect(screen.queryByText('1 of 3 processed')).toBe(null);
  });

  it('keeps re-reading while a batch is still working', async () => {
    vi.useFakeTimers();
    vi.mocked(listBatches).mockImplementation(async () => page([running()]));

    render(<UploadHistoryPage />);
    await tick();
    await tick(BATCH_POLL_INTERVAL_MS);
    await tick(BATCH_POLL_INTERVAL_MS);

    expect(listBatches).toHaveBeenCalledTimes(3);
  });

  it('stops re-reading once every listed batch is final', async () => {
    vi.useFakeTimers();
    vi.mocked(listBatches)
      .mockResolvedValueOnce(page([running(), batch({ batch_id: 'batch-0' })]))
      .mockResolvedValue(page([batch(), batch({ batch_id: 'batch-0' })]));

    render(<UploadHistoryPage />);
    await tick();
    await tick(BATCH_POLL_INTERVAL_MS);
    expect(listBatches).toHaveBeenCalledTimes(2);

    await tick(BATCH_POLL_INTERVAL_MS * 5);

    expect(listBatches).toHaveBeenCalledTimes(2);
  });

  it('never re-reads a history with nothing in progress', async () => {
    vi.useFakeTimers();
    vi.mocked(listBatches).mockResolvedValue(page([batch()]));

    render(<UploadHistoryPage />);
    await tick();
    await tick(BATCH_POLL_INTERVAL_MS * 5);

    expect(listBatches).toHaveBeenCalledTimes(1);
  });

  it('stops re-reading when the page is left', async () => {
    vi.useFakeTimers();
    vi.mocked(listBatches).mockImplementation(async () => page([running()]));

    const { unmount } = render(<UploadHistoryPage />);
    await tick();
    unmount();
    await tick(BATCH_POLL_INTERVAL_MS * 3);

    expect(listBatches).toHaveBeenCalledTimes(1);
  });

  it('refreshes every batch on screen after older ones were loaded', async () => {
    vi.useFakeTimers();
    const older = Array.from({ length: 5 }, (_, index) =>
      batch({ batch_id: `old-${index}` })
    );
    const newest = Array.from({ length: 19 }, (_, index) =>
      batch({ batch_id: `new-${index}` })
    );
    vi.mocked(listBatches)
      .mockResolvedValueOnce(page([running(), ...newest], 25, 'cursor-1'))
      .mockResolvedValueOnce(page(older, 25))
      .mockResolvedValue(page([batch(), ...newest, ...older], 25));

    render(<UploadHistoryPage />);
    await tick();
    fireEvent.click(screen.getByRole('button', { name: 'Show older uploads' }));
    await tick();
    expect(screen.getAllByRole('row')).toHaveLength(26);

    await tick(BATCH_POLL_INTERVAL_MS);

    expect(listBatches).toHaveBeenLastCalledWith({
      before: undefined,
      limit: 25,
    });
    expect(screen.getAllByRole('row')).toHaveLength(26);
    expect(screen.queryByText('1 of 3 processed')).toBe(null);
  });
});

describe('Upload History stays correct as it changes', () => {
  const running = (overrides: Partial<BatchSummary> = {}) =>
    batch({ processing: 1, completed: 2, completed_at: null, ...overrides });

  it('refreshes a batch beyond the first hundred rows', async () => {
    vi.useFakeTimers();
    const first = Array.from({ length: 100 }, (_, index) =>
      batch({ batch_id: `row-${index}` })
    );
    vi.mocked(listBatches)
      // On screen: 101 batches, only the last one still running.
      .mockResolvedValueOnce(
        page([...first, running({ batch_id: 'row-100' })], 101)
      )
      // The refresh reads them back a request at a time.
      .mockResolvedValueOnce(page(first, 101, 'cursor-100'))
      .mockResolvedValue(page([batch({ batch_id: 'row-100' })], 101));

    render(<UploadHistoryPage />);
    await tick();
    expect(screen.getAllByText('2 of 3 processed')).not.toHaveLength(0);

    await tick(BATCH_POLL_INTERVAL_MS);

    expect(listBatches).toHaveBeenCalledTimes(3);
    expect(listBatches).toHaveBeenLastCalledWith({
      before: 'cursor-100',
      limit: 20,
    });
    expect(screen.getAllByRole('row')).toHaveLength(102);
    expect(screen.queryByText('2 of 3 processed')).toBe(null);
    // Everything is final now, so it stops.
    await tick(BATCH_POLL_INTERVAL_MS * 3);
    expect(listBatches).toHaveBeenCalledTimes(3);
  });

  it('drops a batch that is gone after a refresh', async () => {
    vi.useFakeTimers();
    vi.mocked(listBatches)
      .mockResolvedValueOnce(page([running(), batch({ batch_id: 'gone' })]))
      .mockResolvedValue(page([batch()]));

    render(<UploadHistoryPage />);
    await tick();
    expect(screen.getAllByRole('row')).toHaveLength(3);

    await tick(BATCH_POLL_INTERVAL_MS);

    expect(screen.getAllByRole('row')).toHaveLength(2);
  });

  it('offers older uploads only while the server says there are more', async () => {
    vi.mocked(listBatches)
      // The total alone would suggest more; the cursor says there are none.
      .mockResolvedValueOnce(page([batch()], 2, null));

    render(<UploadHistoryPage />);

    expect(await screen.findByText('3 files')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Show older uploads' })).toBe(
      null
    );
  });

  it('keeps re-reading a batch that can still receive files', async () => {
    vi.useFakeTimers();
    vi.mocked(listBatches)
      // One file so far, already finished, but the run is still sending.
      .mockResolvedValueOnce(
        page([batch({ total: 1, completed: 1, sealed: false })])
      )
      .mockResolvedValue(page([batch({ total: 2, completed: 2 })]));

    render(<UploadHistoryPage />);
    await tick();
    expect(screen.getByText('1 file')).toBeTruthy();

    await tick(BATCH_POLL_INTERVAL_MS);

    expect(listBatches).toHaveBeenCalledTimes(2);
    expect(screen.getByText('2 files')).toBeTruthy();
  });
});

describe('Upload History when it changes while older uploads load', () => {
  it('removes a batch that went away, and corrects the count', async () => {
    const rest = Array.from({ length: 19 }, (_, index) =>
      batch({ batch_id: `kept-${index}` })
    );
    vi.mocked(listBatches)
      .mockResolvedValueOnce(
        page([batch({ batch_id: 'trashed' }), ...rest], 21, 'cursor-1')
      )
      // Its only file was trashed before "Show older uploads" was pressed.
      .mockResolvedValueOnce(page([batch({ batch_id: 'oldest' })], 20))
      .mockResolvedValue(page([...rest, batch({ batch_id: 'oldest' })], 20));

    render(<UploadHistoryPage />);
    fireEvent.click(
      await screen.findByRole('button', { name: 'Show older uploads' })
    );

    const hrefs = () =>
      screen.getAllByRole('link').map((link) => link.getAttribute('href'));
    await waitFor(() => expect(hrefs()).not.toContain('/history/trashed'));
    // The header row plus the twenty batches that are left.
    expect(screen.getAllByRole('row')).toHaveLength(21);
    expect(hrefs()).toContain('/history/oldest');
    expect(screen.queryByRole('button', { name: 'Show older uploads' })).toBe(
      null
    );
  });

  it('a refresh that started earlier does not take loaded rows away', async () => {
    vi.useFakeTimers();
    const working = batch({ processing: 1, completed: 2, completed_at: null });
    const older = batch({ batch_id: 'older' });
    let finishPoll: (value: BatchList) => void = () => {};
    vi.mocked(listBatches)
      .mockResolvedValueOnce(page([working], 2, 'cursor-1'))
      // The refresh for the one row on screen, held open.
      .mockImplementationOnce(
        () => new Promise<BatchList>((resolve) => (finishPoll = resolve))
      )
      .mockResolvedValueOnce(page([older], 2))
      .mockResolvedValue(page([batch(), older], 2));

    render(<UploadHistoryPage />);
    await tick();
    await tick(BATCH_POLL_INTERVAL_MS);
    fireEvent.click(screen.getByRole('button', { name: 'Show older uploads' }));
    await tick();
    expect(screen.getAllByRole('row')).toHaveLength(3);

    // The held refresh now answers for one row only.
    await act(async () => {
      finishPoll(page([working], 2, 'cursor-1'));
    });
    await tick();

    expect(screen.getAllByRole('row')).toHaveLength(3);
  });
});

describe('Upload History when another account signs in elsewhere', () => {
  function signInElsewhere(token: string) {
    localStorage.setItem('token', token);
    act(() => {
      window.dispatchEvent(new StorageEvent('storage', { key: 'token' }));
    });
  }

  afterEach(() => localStorage.clear());

  it("drops the first account's rows and reads the new account's", async () => {
    localStorage.setItem('token', 'alice');
    vi.mocked(listBatches)
      .mockResolvedValueOnce(page([batch({ batch_id: 'alice-1', total: 7 })]))
      .mockResolvedValue(page([batch({ batch_id: 'bob-1', total: 2 })]));

    render(<UploadHistoryPage />);
    expect(await screen.findByText('7 files')).toBeTruthy();

    signInElsewhere('bob');

    expect(screen.queryByText('7 files')).toBe(null);
    expect(await screen.findByText('2 files')).toBeTruthy();
    expect(screen.queryByText('7 files')).toBe(null);
  });

  it('ignores older uploads that arrive after the account changed', async () => {
    localStorage.setItem('token', 'alice');
    let finishOlder: (value: BatchList) => void = () => {};
    vi.mocked(listBatches)
      .mockResolvedValueOnce(
        page([batch({ batch_id: 'alice-1', total: 7 })], 2, 'cursor-1')
      )
      // Alice's "Show older uploads", still in flight when Bob signs in.
      .mockImplementationOnce(
        () => new Promise<BatchList>((resolve) => (finishOlder = resolve))
      )
      .mockResolvedValue(page([batch({ batch_id: 'bob-1', total: 2 })]));

    render(<UploadHistoryPage />);
    fireEvent.click(
      await screen.findByRole('button', { name: 'Show older uploads' })
    );
    signInElsewhere('bob');
    expect(await screen.findByText('2 files')).toBeTruthy();

    await act(async () => {
      finishOlder(page([batch({ batch_id: 'late', total: 9 })]));
    });

    expect(screen.queryByText('9 files')).toBe(null);
    expect(screen.getAllByRole('row')).toHaveLength(2);
  });
});

describe('Upload History copy', () => {
  it('says that only Upload page batches are listed', async () => {
    vi.mocked(listBatches).mockResolvedValue(page([batch()]));
    render(<UploadHistoryPage />);
    await screen.findByText('3 files');
    expect(
      screen.getByText(/Only files sent from the Upload page/)
    ).toBeTruthy();
  });
});
