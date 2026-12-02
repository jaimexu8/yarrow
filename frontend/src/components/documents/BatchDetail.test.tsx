/** US-114: a batch's detail view lists its files and follows their status. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from '@testing-library/react';
import { AxiosError, AxiosHeaders } from 'axios';
import type {
  BatchDocument,
  BatchDocuments,
  BatchSummary,
} from '@/lib/documents';
import {
  BATCH_POLL_INTERVAL_MS,
  BATCH_RETRY_INTERVAL_MS,
} from '@/lib/useBatchDocuments';
import { BatchDetail } from './BatchDetail';

vi.mock('@/lib/documents', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/documents')>();
  return { ...actual, getBatchDocuments: vi.fn() };
});

import { getBatchDocuments } from '@/lib/documents';

function doc(overrides: Partial<BatchDocument> = {}): BatchDocument {
  return {
    id: 'doc-1',
    filename: 'invoice.pdf',
    status: 'completed',
    error_message: null,
    created_at: '2026-11-20T15:30:00',
    ...overrides,
  };
}

const BATCH_ID = '5a99b5c7-68c7-4275-902e-317570f50a54';

/** A page of files with the batch-wide summary the server sends with it. */
function batch(
  documents: BatchDocument[],
  summary: Partial<BatchSummary> = {}
): BatchDocuments {
  const count = (status: string) =>
    documents.filter((doc) => doc.status === status).length;
  return {
    batch_id: BATCH_ID,
    created_at: '2026-11-20T15:30:00',
    documents,
    summary: {
      batch_id: BATCH_ID,
      total: documents.length,
      queued: count('queued'),
      processing: count('processing'),
      completed: count('completed'),
      failed: count('failed'),
      canceled: count('canceled'),
      created_at: '2026-11-20T15:30:00',
      sealed: true,
      ...summary,
    },
    limit: 100,
    offset: 0,
  };
}

function apiError(status: number, detail: string): AxiosError {
  const headers = new AxiosHeaders();
  return new AxiosError('Request failed', 'ERR_BAD_REQUEST', undefined, null, {
    status,
    statusText: '',
    headers,
    config: { headers },
    data: { detail },
  });
}

/** Let pending promises settle, then move the clock forward. */
async function tick(ms = 0) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

function fileRows(): HTMLElement[] {
  return screen.getAllByRole('row').slice(1);
}

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.clearAllMocks();
});

describe('batch detail (criterion 2)', () => {
  it('lists each file with its status and a link to the document', async () => {
    vi.mocked(getBatchDocuments).mockResolvedValue(
      batch([
        doc(),
        doc({
          id: 'doc-2',
          filename: 'scan.png',
          status: 'failed',
          error_message: 'This document could not be processed.',
        }),
        doc({ id: 'doc-3', filename: 'notes.pdf', status: 'canceled' }),
      ])
    );

    render(<BatchDetail batchId={BATCH_ID} />);
    await tick();

    expect(getBatchDocuments).toHaveBeenCalledWith(BATCH_ID, 0);
    const rows = fileRows();
    expect(rows).toHaveLength(3);

    const expected = [
      ['invoice.pdf', '/documents/doc-1', 'Completed'],
      ['scan.png', '/documents/doc-2', 'Failed'],
      ['notes.pdf', '/documents/doc-3', 'Canceled'],
    ];
    expected.forEach(([filename, href, status], index) => {
      const row = within(rows[index]);
      const link = row.getByRole('link', { name: filename });
      expect(link.getAttribute('href')).toBe(href);
      expect(row.getByText(status)).toBeTruthy();
    });
    expect(
      within(rows[1]).getByText('This document could not be processed.')
    ).toBeTruthy();
    expect(
      screen.getByText('All 3 files finished, 1 failed, 1 canceled')
    ).toBeTruthy();
  });

  it('links back to Upload History', async () => {
    vi.mocked(getBatchDocuments).mockResolvedValue(batch([doc()]));
    render(<BatchDetail batchId={BATCH_ID} />);
    await tick();
    expect(
      screen.getByRole('link', { name: 'Upload History' }).getAttribute('href')
    ).toBe('/history');
  });

  it('explains a batch whose files were all deleted', async () => {
    vi.mocked(getBatchDocuments).mockResolvedValue(batch([]));
    render(<BatchDetail batchId={BATCH_ID} />);
    await tick();
    expect(screen.getByText('No files left in this upload')).toBeTruthy();
    expect(
      screen.getByRole('link', { name: 'Trash' }).getAttribute('href')
    ).toBe('/trash');
  });
});

describe('batch detail while processing (criterion 3)', () => {
  it('updates a file whose status changes, without a reload', async () => {
    vi.mocked(getBatchDocuments)
      .mockResolvedValueOnce(
        batch([doc({ status: 'processing' }), doc({ id: 'doc-2' })])
      )
      .mockResolvedValueOnce(
        batch([doc({ status: 'completed' }), doc({ id: 'doc-2' })])
      );

    render(<BatchDetail batchId={BATCH_ID} />);
    await tick();

    expect(within(fileRows()[0]).getByText('Processing')).toBeTruthy();
    expect(screen.getByText('1 of 2 processed')).toBeTruthy();
    expect(screen.getByText(/Updating automatically/)).toBeTruthy();

    await tick(BATCH_POLL_INTERVAL_MS);

    expect(getBatchDocuments).toHaveBeenCalledTimes(2);
    expect(within(fileRows()[0]).getByText('Completed')).toBeTruthy();
    expect(within(fileRows()[0]).queryByText('Processing')).toBe(null);
    expect(screen.getByText('All 2 files finished')).toBeTruthy();
  });

  it('keeps refreshing while a file is queued', async () => {
    vi.mocked(getBatchDocuments).mockResolvedValue(
      batch([doc({ status: 'queued' })])
    );

    render(<BatchDetail batchId={BATCH_ID} />);
    await tick();
    await tick(BATCH_POLL_INTERVAL_MS);
    await tick(BATCH_POLL_INTERVAL_MS);

    expect(getBatchDocuments).toHaveBeenCalledTimes(3);
  });

  it('stops refreshing once every file is final', async () => {
    vi.mocked(getBatchDocuments)
      .mockResolvedValueOnce(batch([doc({ status: 'processing' })]))
      .mockResolvedValue(batch([doc({ status: 'failed' })]));

    render(<BatchDetail batchId={BATCH_ID} />);
    await tick();
    await tick(BATCH_POLL_INTERVAL_MS);
    expect(getBatchDocuments).toHaveBeenCalledTimes(2);

    await tick(BATCH_POLL_INTERVAL_MS * 5);

    expect(getBatchDocuments).toHaveBeenCalledTimes(2);
    expect(screen.queryByText(/Updating automatically/)).toBe(null);
  });

  it('does not refresh a batch that was already finished', async () => {
    vi.mocked(getBatchDocuments).mockResolvedValue(batch([doc()]));

    render(<BatchDetail batchId={BATCH_ID} />);
    await tick();
    await tick(BATCH_POLL_INTERVAL_MS * 5);

    expect(getBatchDocuments).toHaveBeenCalledTimes(1);
  });

  it('stops refreshing when the page is left', async () => {
    vi.mocked(getBatchDocuments).mockResolvedValue(
      batch([doc({ status: 'processing' })])
    );

    const { unmount } = render(<BatchDetail batchId={BATCH_ID} />);
    await tick();
    unmount();
    await tick(BATCH_POLL_INTERVAL_MS * 3);

    expect(getBatchDocuments).toHaveBeenCalledTimes(1);
  });
});

describe('batch detail errors', () => {
  it("says the upload was not found for someone else's or an unknown batch", async () => {
    vi.mocked(getBatchDocuments).mockRejectedValue(
      apiError(404, 'Batch not found')
    );

    render(<BatchDetail batchId={BATCH_ID} />);
    await tick();
    await tick(BATCH_RETRY_INTERVAL_MS * 2);

    expect(screen.getByText('Upload not found')).toBeTruthy();
    expect(screen.queryByRole('table')).toBe(null);
    // A 404 is final: asking again would not change the answer.
    expect(getBatchDocuments).toHaveBeenCalledTimes(1);
  });

  it('shows an error when the batch cannot be loaded, then recovers', async () => {
    vi.mocked(getBatchDocuments)
      .mockRejectedValueOnce(apiError(500, 'Server error'))
      .mockResolvedValue(batch([doc()]));

    render(<BatchDetail batchId={BATCH_ID} />);
    await tick();

    expect(screen.getByRole('alert').textContent).toContain(
      "Couldn't load this upload"
    );
    expect(screen.queryByRole('table')).toBe(null);

    await tick(BATCH_RETRY_INTERVAL_MS);

    expect(screen.queryByRole('alert')).toBe(null);
    expect(screen.getByRole('link', { name: 'invoice.pdf' })).toBeTruthy();
  });

  it('keeps the files on screen when a refresh fails', async () => {
    vi.mocked(getBatchDocuments)
      .mockResolvedValueOnce(batch([doc({ status: 'processing' })]))
      .mockRejectedValueOnce(apiError(500, 'Server error'))
      .mockResolvedValue(batch([doc()]));

    render(<BatchDetail batchId={BATCH_ID} />);
    await tick();
    await tick(BATCH_POLL_INTERVAL_MS);

    expect(screen.getByRole('alert').textContent).toContain(
      "Couldn't refresh this upload"
    );
    expect(within(fileRows()[0]).getByText('Processing')).toBeTruthy();

    await tick(BATCH_RETRY_INTERVAL_MS);

    expect(screen.queryByRole('alert')).toBe(null);
    expect(within(fileRows()[0]).getByText('Completed')).toBeTruthy();
  });
});

describe('batch detail for a run that is still sending files', () => {
  it('keeps refreshing until the run is sealed, then stops', async () => {
    vi.mocked(getBatchDocuments)
      // The first file is already finished; a second is still uploading.
      .mockResolvedValueOnce(batch([doc()], { sealed: false }))
      .mockResolvedValue(batch([doc(), doc({ id: 'doc-2' })]));

    render(<BatchDetail batchId={BATCH_ID} />);
    await tick();
    expect(fileRows()).toHaveLength(1);
    expect(screen.getByText(/Updating automatically/)).toBeTruthy();

    await tick(BATCH_POLL_INTERVAL_MS);

    expect(fileRows()).toHaveLength(2);
    expect(screen.queryByText(/Updating automatically/)).toBe(null);
    await tick(BATCH_POLL_INTERVAL_MS * 3);
    expect(getBatchDocuments).toHaveBeenCalledTimes(2);
  });
});

describe('batch detail for a large batch', () => {
  const files = (from: number, count: number, status = 'completed') =>
    Array.from({ length: count }, (_, index) =>
      doc({
        id: `doc-${from + index}`,
        filename: `file-${from + index}.pdf`,
        status: status as BatchDocument['status'],
      })
    );

  it('shows the first page and loads more files on request', async () => {
    vi.mocked(getBatchDocuments)
      .mockResolvedValueOnce(batch(files(0, 100), { total: 130 }))
      .mockResolvedValueOnce(batch(files(100, 30), { total: 130 }))
      // Loading more is followed by one read of the files now on screen.
      .mockResolvedValueOnce(batch(files(0, 100), { total: 130 }))
      .mockResolvedValueOnce(batch(files(100, 30), { total: 130 }));

    render(<BatchDetail batchId={BATCH_ID} />);
    await tick();
    expect(fileRows()).toHaveLength(100);
    expect(screen.getByText('Showing 100 of 130 files')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Show more files' }));
    await tick();

    expect(getBatchDocuments).toHaveBeenCalledWith(BATCH_ID, 100);
    expect(fileRows()).toHaveLength(130);
    expect(screen.queryByRole('button', { name: 'Show more files' })).toBe(
      null
    );
  });

  it('keeps refreshing when the running file is on a page not yet read', async () => {
    vi.mocked(getBatchDocuments)
      .mockResolvedValueOnce(
        batch(files(0, 100), { total: 130, completed: 129, processing: 1 })
      )
      .mockResolvedValue(batch(files(0, 100), { total: 130, completed: 130 }));

    render(<BatchDetail batchId={BATCH_ID} />);
    await tick();
    expect(screen.getByText('129 of 130 processed')).toBeTruthy();

    await tick(BATCH_POLL_INTERVAL_MS);

    expect(getBatchDocuments).toHaveBeenCalledTimes(2);
    expect(screen.getByText('All 130 files finished')).toBeTruthy();
    await tick(BATCH_POLL_INTERVAL_MS * 3);
    expect(getBatchDocuments).toHaveBeenCalledTimes(2);
  });
});

describe('batch detail when files change while more are loaded', () => {
  const files = (from: number, count: number) =>
    Array.from({ length: count }, (_, index) =>
      doc({ id: `doc-${from + index}`, filename: `file-${from + index}.pdf` })
    );

  it('still shows the last file after an earlier one was deleted', async () => {
    vi.mocked(getBatchDocuments)
      .mockResolvedValueOnce(batch(files(0, 100), { total: 101 }))
      // File 0 was trashed, so the next offset is past the end.
      .mockResolvedValueOnce(batch([], { total: 100, completed: 100 }))
      .mockResolvedValue(batch(files(1, 100), { total: 100 }));

    render(<BatchDetail batchId={BATCH_ID} />);
    await tick();
    fireEvent.click(screen.getByRole('button', { name: 'Show more files' }));
    await tick();
    await tick();

    expect(screen.getByText('file-100.pdf')).toBeTruthy();
    expect(screen.queryByText('file-0.pdf')).toBe(null);
    expect(fileRows()).toHaveLength(100);
  });

  it('says so when more files cannot be loaded, and lets the user retry', async () => {
    vi.mocked(getBatchDocuments)
      .mockResolvedValueOnce(batch(files(0, 100), { total: 130 }))
      .mockRejectedValueOnce(apiError(500, 'Something went wrong'));

    render(<BatchDetail batchId={BATCH_ID} />);
    await tick();
    fireEvent.click(screen.getByRole('button', { name: 'Show more files' }));
    await tick();

    expect(screen.getByRole('alert').textContent).toContain(
      "Couldn't load more files"
    );
    expect(
      screen.getByRole('button', { name: 'Show more files' })
    ).toBeTruthy();
  });

  it('keeps refreshing while a file on screen is not final, whatever the summary says', async () => {
    vi.mocked(getBatchDocuments)
      // Read a moment apart: the summary already counts the file as done.
      .mockResolvedValueOnce(
        batch([doc({ status: 'processing' })], { processing: 0, completed: 1 })
      )
      .mockResolvedValue(batch([doc({ status: 'completed' })]));

    render(<BatchDetail batchId={BATCH_ID} />);
    await tick();
    expect(within(fileRows()[0]).getByText('Processing')).toBeTruthy();

    await tick(BATCH_POLL_INTERVAL_MS);

    expect(getBatchDocuments).toHaveBeenCalledTimes(2);
    expect(within(fileRows()[0]).getByText('Completed')).toBeTruthy();
  });
});

describe('batch detail for a link that cannot be a batch', () => {
  it('says not found without asking the server', async () => {
    render(<BatchDetail batchId="not-a-uuid" />);
    await tick();
    await tick(BATCH_RETRY_INTERVAL_MS * 3);

    expect(screen.getByText('Upload not found')).toBeTruthy();
    expect(getBatchDocuments).not.toHaveBeenCalled();
  });

  it('does not retry an id the server could not read', async () => {
    vi.mocked(getBatchDocuments).mockRejectedValue(
      apiError(422, 'Input should be a valid UUID')
    );

    render(<BatchDetail batchId={BATCH_ID} />);
    await tick();
    await tick(BATCH_RETRY_INTERVAL_MS * 3);

    expect(screen.getByText('Upload not found')).toBeTruthy();
    expect(getBatchDocuments).toHaveBeenCalledTimes(1);
  });
});

describe('batch detail when another account signs in elsewhere', () => {
  afterEach(() => localStorage.clear());

  it("does not keep the first account's files on screen", async () => {
    localStorage.setItem('token', 'alice');
    vi.mocked(getBatchDocuments)
      .mockResolvedValueOnce(batch([doc({ filename: 'alice-private.pdf' })]))
      .mockRejectedValue(apiError(404, 'Batch not found'));

    render(<BatchDetail batchId={BATCH_ID} />);
    await tick();
    expect(screen.getByText('alice-private.pdf')).toBeTruthy();

    localStorage.setItem('token', 'bob');
    act(() => {
      window.dispatchEvent(new StorageEvent('storage', { key: 'token' }));
    });
    expect(screen.queryByText('alice-private.pdf')).toBe(null);
    await tick();

    expect(screen.getByText('Upload not found')).toBeTruthy();
    expect(screen.queryByText('alice-private.pdf')).toBe(null);
  });
});
