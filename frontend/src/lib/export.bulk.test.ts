import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import api from './api';
import { toApiError } from './errors';
import {
  blockedDocumentsFromError,
  EXPORT_FORMAT_OPTIONS,
  exportDocumentsAsZip,
} from './export';

vi.mock('./api', () => ({
  default: { get: vi.fn(), post: vi.fn() },
}));

function zipResponse(disposition: string | null) {
  return {
    data: new Blob(['PK'], { type: 'application/zip' }),
    headers: disposition ? { 'content-disposition': disposition } : {},
  };
}

// Records the download name of the anchor the helper clicks.
function captureClickedName() {
  const names: string[] = [];
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
    this: HTMLAnchorElement
  ) {
    names.push(this.download);
  });
  return () => {
    expect(names).toHaveLength(1);
    return names[0];
  };
}

function rejection(status: number, body: unknown) {
  return Object.assign(new Error(`Request failed with status ${status}`), {
    isAxiosError: true,
    response: {
      status,
      data: new Blob([JSON.stringify(body)], { type: 'application/json' }),
    },
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  // jsdom does not implement object URLs
  vi.stubGlobal('URL', {
    ...URL,
    createObjectURL: vi.fn(() => 'blob:test-url'),
    revokeObjectURL: vi.fn(),
  });
});

afterEach(() => {
  vi.restoreAllMocks();
});

test('posts the selected ids and format and saves the zip under the server name', async () => {
  const name = captureClickedName();
  vi.mocked(api.post).mockResolvedValueOnce(
    zipResponse('attachment; filename="yarrow-export-csv-20260101-120000.zip"')
  );

  await exportDocumentsAsZip(['doc-1', 'doc-2'], 'csv');

  expect(api.post).toHaveBeenCalledWith(
    '/api/v1/documents/bulk-export',
    { document_ids: ['doc-1', 'doc-2'], format: 'csv' },
    { responseType: 'blob' }
  );
  expect(name()).toBe('yarrow-export-csv-20260101-120000.zip');
  expect(URL.createObjectURL).toHaveBeenCalledTimes(1);
  expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:test-url');
});

test('falls back to a zip name when no header is sent', async () => {
  const name = captureClickedName();
  vi.mocked(api.post).mockResolvedValueOnce(zipResponse(null));

  await exportDocumentsAsZip(['doc-1'], 'markdown');

  expect(name()).toBe('yarrow-export-markdown.zip');
});

test('a rejection names the unfinished documents and why', async () => {
  vi.mocked(api.post).mockRejectedValueOnce(
    rejection(409, {
      detail: {
        detail:
          '1 selected document has not finished processing, so it cannot be exported yet.',
        code: 'DOCUMENTS_NOT_PROCESSED',
        documents: [
          {
            document_id: 'doc-2',
            filename: 'pending.pdf',
            status: 'processing',
            reason: 'Still being processed',
          },
        ],
      },
    })
  );

  const caught = await exportDocumentsAsZip(['doc-1', 'doc-2'], 'text').catch(
    (err) => err
  );

  expect(toApiError(caught).code).toBe('DOCUMENTS_NOT_PROCESSED');
  expect(toApiError(caught).message).toMatch(/has not finished processing/);
  expect(blockedDocumentsFromError(caught)).toEqual([
    {
      document_id: 'doc-2',
      filename: 'pending.pdf',
      status: 'processing',
      reason: 'Still being processed',
    },
  ]);
});

test('other failures name no documents', async () => {
  vi.mocked(api.post).mockRejectedValueOnce(
    rejection(404, {
      detail: {
        detail: 'One or more of the selected documents could not be found.',
        code: 'DOCUMENTS_NOT_FOUND',
        documents: [],
      },
    })
  );

  const caught = await exportDocumentsAsZip(['doc-1'], 'json').catch(
    (err) => err
  );

  expect(toApiError(caught).message).toBe(
    'One or more of the selected documents could not be found.'
  );
  expect(blockedDocumentsFromError(caught)).toEqual([]);
  expect(blockedDocumentsFromError(new Error('boom'))).toEqual([]);
});

test('offers the four formats the single export has', () => {
  expect(EXPORT_FORMAT_OPTIONS.map((option) => option.format)).toEqual([
    'markdown',
    'text',
    'json',
    'csv',
  ]);
});
