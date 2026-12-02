/** US-114: reading the upload history and a batch's files from the API. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import api from './api';
import {
  BATCH_PAGE_SIZE,
  fileCount,
  formatUploadDate,
  getBatchDocuments,
  BATCH_FILES_PAGE_SIZE,
  isBatchOpen,
  listBatches,
  type BatchSummary,
} from './documents';

vi.mock('./api', () => ({
  default: { get: vi.fn(), post: vi.fn() },
}));

afterEach(() => {
  vi.clearAllMocks();
});

describe('listBatches', () => {
  it('asks for the newest page by default', async () => {
    const page = {
      batches: [],
      total: 0,
      limit: BATCH_PAGE_SIZE,
      next_cursor: null,
    };
    vi.mocked(api.get).mockResolvedValue({ data: page });

    expect(await listBatches()).toEqual(page);
    expect(api.get).toHaveBeenCalledWith('/api/v1/documents/batches', {
      params: { limit: BATCH_PAGE_SIZE },
    });
  });

  it("continues from an earlier page's cursor", async () => {
    vi.mocked(api.get).mockResolvedValue({ data: {} });
    await listBatches({ before: 'cursor-1', limit: 50 });
    expect(api.get).toHaveBeenCalledWith('/api/v1/documents/batches', {
      params: { limit: 50, before: 'cursor-1' },
    });
  });
});

describe('getBatchDocuments', () => {
  it("reads the first page of the batch's files by default", async () => {
    const data = { batch_id: 'b1', created_at: null, documents: [] };
    vi.mocked(api.get).mockResolvedValue({ data });

    expect(await getBatchDocuments('b1')).toEqual(data);
    expect(api.get).toHaveBeenCalledWith(
      '/api/v1/documents/batches/b1/documents',
      { params: { limit: BATCH_FILES_PAGE_SIZE, offset: 0 } }
    );
  });

  it('reads a later page by offset', async () => {
    vi.mocked(api.get).mockResolvedValue({ data: {} });
    await getBatchDocuments('b1', 200);
    expect(api.get).toHaveBeenCalledWith(
      '/api/v1/documents/batches/b1/documents',
      { params: { limit: BATCH_FILES_PAGE_SIZE, offset: 200 } }
    );
  });
});

describe('isBatchOpen', () => {
  const summary = (overrides: Partial<BatchSummary>): BatchSummary => ({
    batch_id: 'b1',
    total: 2,
    queued: 0,
    processing: 0,
    completed: 2,
    failed: 0,
    canceled: 0,
    created_at: null,
    sealed: true,
    ...overrides,
  });

  it('is open while a file is queued or processing', () => {
    expect(isBatchOpen(summary({ completed: 1, processing: 1 }))).toBe(true);
    expect(isBatchOpen(summary({ completed: 1, queued: 1 }))).toBe(true);
  });

  it('is open while more files can still join, even if all are final', () => {
    expect(isBatchOpen(summary({ sealed: false }))).toBe(true);
  });

  it('is over once it is sealed and every file is final', () => {
    expect(isBatchOpen(summary({}))).toBe(false);
    expect(isBatchOpen(summary({ completed: 1, failed: 1 }))).toBe(false);
  });

  it('treats a summary without a seal state as sealed', () => {
    expect(isBatchOpen(summary({ sealed: undefined }))).toBe(false);
  });
});

describe('display helpers', () => {
  it('pluralizes the file count', () => {
    expect(fileCount(1)).toBe('1 file');
    expect(fileCount(0)).toBe('0 files');
    expect(fileCount(4)).toBe('4 files');
  });

  it('formats the upload date from a naive UTC timestamp', () => {
    const expected = new Date('2026-11-20T15:30:00Z').toLocaleString(
      undefined,
      { dateStyle: 'medium', timeStyle: 'short' }
    );
    expect(formatUploadDate('2026-11-20T15:30:00')).toBe(expected);
    expect(formatUploadDate(null)).toBe('Unknown date');
  });
});
