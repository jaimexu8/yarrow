/** US-113: choosing a destination folder on the Upload page. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import type { UploadOutcome } from '@/lib/documents';
import type { Folder } from '@/lib/folders';
import {
  RESUMABLE_THRESHOLD_BYTES,
  type ResumableOutcome,
} from '@/lib/resumableUpload';
import { storeBatchId } from '@/lib/useBatchProgress';
import UploadPage from './page';

const state = vi.hoisted(() => ({
  folders: [] as Folder[],
  calls: [] as { name: string; folderId?: string }[],
  outcomes: [] as UploadOutcome[],
}));

vi.mock('@/lib/folders', () => ({
  listFolders: async () => state.folders,
}));

vi.mock('@/lib/documents', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/documents')>()),
  uploadDocument: async (
    file: File,
    _uploadId: string,
    _onProgress: (n: number) => void,
    _batchId?: string,
    _allowDuplicate?: boolean,
    _password?: string,
    folderId?: string
  ): Promise<UploadOutcome> => {
    state.calls.push({ name: file.name, folderId });
    return (
      state.outcomes.shift() ?? {
        kind: 'accepted',
        documentId: 'doc',
        processingStarted: true,
      }
    );
  },
}));

vi.mock('@/lib/resumableUpload', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/resumableUpload')>()),
  uploadResumable: async (
    file: File,
    options: { folderId?: string }
  ): Promise<ResumableOutcome> => {
    state.calls.push({ name: file.name, folderId: options.folderId });
    return { kind: 'accepted', documentId: 'big', processingStarted: true };
  },
}));

vi.mock('@/lib/batchNotifications', () => ({
  sealBatch: async () => {},
  announceBatchActivity: () => {},
}));

vi.mock('@/components/documents/BatchProgressPanel', () => ({
  BatchProgressPanel: () => null,
}));

vi.mock('@/components/documents/DocumentList', () => ({
  DocumentList: () => null,
}));

const receipts: Folder = { id: 'folder-1', name: 'Receipts', created_at: null };
const taxes: Folder = { id: 'folder-2', name: 'Taxes', created_at: null };

function pdf(name: string) {
  return new File(['%PDF-1.4'], name, { type: 'application/pdf' });
}

function largePdf(name: string) {
  const file = pdf(name);
  Object.defineProperty(file, 'size', {
    value: RESUMABLE_THRESHOLD_BYTES + 1,
  });
  return file;
}

function choose(...files: File[]) {
  const input = document.querySelector('input[type=file]') as HTMLInputElement;
  fireEvent.change(input, { target: { files } });
}

async function pickFolder(name: string) {
  const picker = await screen.findByLabelText('Destination folder');
  fireEvent.change(picker, {
    target: { value: state.folders.find((f) => f.name === name)?.id ?? '' },
  });
}

beforeEach(() => {
  state.folders = [receipts, taxes];
  state.calls = [];
  state.outcomes = [];
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  act(() => storeBatchId(null));
});

describe('Upload page destination folder (US-113)', () => {
  it('sends every file of the run to the chosen folder', async () => {
    render(<UploadPage />);
    await pickFolder('Receipts');
    choose(pdf('small.pdf'), largePdf('big.pdf'));
    fireEvent.click(screen.getByRole('button', { name: 'Upload 2 files' }));

    await waitFor(() => expect(state.calls).toHaveLength(2));
    expect(state.calls).toEqual([
      { name: 'small.pdf', folderId: 'folder-1' },
      { name: 'big.pdf', folderId: 'folder-1' },
    ]);
  });

  it('leaves files unfiled when no folder is chosen', async () => {
    render(<UploadPage />);
    expect(
      (
        (await screen.findByLabelText(
          'Destination folder'
        )) as HTMLSelectElement
      ).value
    ).toBe('');
    choose(pdf('a.pdf'));
    fireEvent.click(screen.getByRole('button', { name: 'Upload 1 file' }));

    await waitFor(() => expect(state.calls).toHaveLength(1));
    expect(state.calls[0]).toEqual({ name: 'a.pdf', folderId: undefined });
  });

  it('hides the picker when the user has no folders', async () => {
    state.folders = [];
    render(<UploadPage />);
    choose(pdf('a.pdf'));
    await screen.findByRole('button', { name: 'Upload 1 file' });

    expect(screen.queryByLabelText('Destination folder')).toBeNull();
  });

  it('retries a failed file into the folder it was first sent to', async () => {
    state.outcomes = [{ kind: 'failed', message: 'Network error' }];
    render(<UploadPage />);
    await pickFolder('Receipts');
    choose(pdf('a.pdf'));
    fireEvent.click(screen.getByRole('button', { name: 'Upload 1 file' }));
    const retry = await screen.findByRole('button', { name: 'Retry a.pdf' });

    // a later choice applies to new uploads, not to the retry.
    await pickFolder('Taxes');
    fireEvent.click(retry);

    await waitFor(() => expect(state.calls).toHaveLength(2));
    expect(state.calls.map((call) => call.folderId)).toEqual([
      'folder-1',
      'folder-1',
    ]);
  });
});
