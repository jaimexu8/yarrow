/**
 * "Export selected" on the document library (US-115): the action in the bulk
 * bar, the format choice, the busy state, and how unfinished documents and
 * failures are explained.
 */
import { afterEach, beforeAll, expect, test, vi } from 'vitest';
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from '@testing-library/react';
import type { DocumentStatus, DocumentSummary } from '@/lib/documents';
import { exportDocumentsAsZip } from '@/lib/export';
import { listFolders } from '@/lib/folders';
import { DocumentLibrary } from './DocumentTable';

const state = vi.hoisted(() => ({
  documents: [] as DocumentSummary[],
  reload: vi.fn(),
}));

vi.mock('@/lib/useDocuments', () => ({
  useDocuments: () => ({
    documents: state.documents,
    error: null,
    replace: vi.fn(),
    remove: vi.fn(),
    reload: state.reload,
  }),
}));

vi.mock('@/lib/export', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/export')>();
  return { ...actual, exportDocumentsAsZip: vi.fn() };
});

vi.mock('@/context/AuthContext', () => ({
  useAuth: () => ({ user: { id: 'me' } }),
}));

vi.mock('@/lib/viewer', () => ({
  setDocumentPassword: vi.fn(),
}));

vi.mock('@/lib/folders', () => ({
  listFolders: vi.fn(async () => []),
  createFolder: vi.fn(),
  renameFolder: vi.fn(),
  deleteFolder: vi.fn(),
}));

beforeAll(() => {
  // the dialog is a native <dialog>, which jsdom does not implement.
  HTMLDialogElement.prototype.showModal = vi.fn(function (
    this: HTMLDialogElement
  ) {
    this.open = true;
  });
  HTMLDialogElement.prototype.close = vi.fn(function (this: HTMLDialogElement) {
    this.open = false;
  });
});

function makeDoc(
  id: string,
  filename: string,
  status: DocumentStatus | null
): DocumentSummary {
  return {
    id,
    filename,
    file_size_bytes: 1000,
    file_type: 'application/pdf',
    page_count: 1,
    status,
    error_message: null,
    error_stage: null,
    created_at: '2025-01-01T00:00:00',
    folder_id: null,
    tags: [],
  };
}

const DOCS: DocumentSummary[] = [
  makeDoc('a', 'report-a.pdf', 'completed'),
  makeDoc('b', 'report-b.pdf', 'completed'),
  makeDoc('c', 'invoice-c.pdf', 'failed'),
  makeDoc('d', 'notes-d.pdf', 'queued'),
  makeDoc('e', 'scan-e.pdf', 'processing'),
  makeDoc('f', 'old-f.pdf', 'canceled'),
];

function select(...filenames: string[]) {
  for (const filename of filenames) {
    fireEvent.click(
      screen.getByRole('checkbox', { name: `Select ${filename}` })
    );
  }
}

async function openExportDialog() {
  fireEvent.click(screen.getByRole('button', { name: 'Export selected' }));
  return screen.findByRole('dialog');
}

/** An axios-shaped rejection carrying the server's JSON error body. */
function rejection(status: number, detail: unknown) {
  return Object.assign(new Error(`Request failed with status ${status}`), {
    isAxiosError: true,
    response: { status, data: { detail } },
  });
}

afterEach(() => {
  state.documents = [];
  cleanup();
  vi.clearAllMocks();
  vi.mocked(listFolders).mockResolvedValue([]);
});

test('Export selected appears in the bulk bar only while rows are selected', () => {
  state.documents = DOCS;
  render(<DocumentLibrary />);
  expect(screen.queryByRole('button', { name: 'Export selected' })).toBeNull();

  select('report-a.pdf');

  const bar = screen.getByRole('group', {
    name: 'Actions for the selected documents',
  });
  expect(
    within(bar).getByRole('button', { name: 'Export selected' })
  ).toBeTruthy();

  fireEvent.click(screen.getByRole('button', { name: 'Clear selection' }));
  expect(screen.queryByRole('button', { name: 'Export selected' })).toBeNull();
});

test('the dialog offers the same formats as the single export', async () => {
  state.documents = DOCS;
  render(<DocumentLibrary />);
  select('report-a.pdf', 'report-b.pdf');

  const dialog = await openExportDialog();

  expect(
    within(dialog).getByRole('heading', { name: 'Export 2 documents' })
  ).toBeTruthy();
  const formats = within(dialog).getAllByRole('radio');
  expect(formats.map((radio) => radio.getAttribute('value'))).toEqual([
    'markdown',
    'text',
    'json',
    'csv',
  ]);
  expect(
    (within(dialog).getByLabelText('Markdown (.md)') as HTMLInputElement)
      .checked
  ).toBe(true);
});

test('exports the selected documents in the chosen format', async () => {
  state.documents = DOCS;
  vi.mocked(exportDocumentsAsZip).mockResolvedValue();
  render(<DocumentLibrary />);
  select('report-a.pdf', 'report-b.pdf');

  const dialog = await openExportDialog();
  fireEvent.click(within(dialog).getByLabelText('Tables (.csv)'));
  fireEvent.click(
    within(dialog).getByRole('button', { name: 'Export 2 documents' })
  );

  await vi.waitFor(() =>
    expect(exportDocumentsAsZip).toHaveBeenCalledWith(['a', 'b'], 'csv')
  );
  // the dialog closes once the download has started; the selection stays.
  await vi.waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  expect(screen.getByText('2 documents selected')).toBeTruthy();
});

test('shows a busy state while the zip is being prepared', async () => {
  state.documents = DOCS;
  let finish: () => void = () => {};
  vi.mocked(exportDocumentsAsZip).mockReturnValue(
    new Promise<void>((resolve) => {
      finish = resolve;
    })
  );
  render(<DocumentLibrary />);
  select('report-a.pdf');

  const dialog = await openExportDialog();
  fireEvent.click(
    within(dialog).getByRole('button', { name: 'Export 1 document' })
  );

  expect(await within(dialog).findByText(/Preparing your ZIP/)).toBeTruthy();
  const busyButton = within(dialog).getByRole('button', {
    name: /Preparing ZIP/,
  });
  expect(busyButton.hasAttribute('disabled')).toBe(true);
  expect(busyButton.getAttribute('aria-busy')).toBe('true');
  expect(
    within(dialog)
      .getByRole('button', { name: 'Cancel' })
      .hasAttribute('disabled')
  ).toBe(true);
  expect(exportDocumentsAsZip).toHaveBeenCalledTimes(1);

  finish();
  await vi.waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
});

test('explains which selected documents are unfinished and why, and leaves them out', async () => {
  state.documents = DOCS;
  vi.mocked(exportDocumentsAsZip).mockResolvedValue();
  render(<DocumentLibrary />);
  select(
    'report-a.pdf',
    'invoice-c.pdf',
    'notes-d.pdf',
    'scan-e.pdf',
    'old-f.pdf'
  );

  const dialog = await openExportDialog();

  expect(
    within(dialog).getByText(
      /Only documents that have finished processing can be exported\. 4 of the selected documents will be left out/
    )
  ).toBeTruthy();
  const list = within(dialog).getByRole('list', {
    name: 'Documents that cannot be exported',
  });
  expect(
    within(list)
      .getAllByRole('listitem')
      .map((item) => item.textContent)
  ).toEqual([
    'invoice-c.pdf: Processing failed',
    'notes-d.pdf: Waiting to be processed',
    'scan-e.pdf: Still being processed',
    'old-f.pdf: Processing was canceled',
  ]);
  // the finished document is not listed as a problem.
  expect(within(list).queryByText('report-a.pdf')).toBeNull();

  fireEvent.click(
    within(dialog).getByRole('button', { name: 'Export 1 document' })
  );
  await vi.waitFor(() =>
    expect(exportDocumentsAsZip).toHaveBeenCalledWith(['a'], 'markdown')
  );
});

test('cannot export when none of the selection is finished, and says why', async () => {
  state.documents = DOCS;
  render(<DocumentLibrary />);
  select('notes-d.pdf');

  const dialog = await openExportDialog();

  expect(
    within(dialog).getByText(/none of the selected document has/)
  ).toBeTruthy();
  expect(
    within(dialog).getByText('Waiting to be processed', { exact: false })
  ).toBeTruthy();
  const button = within(dialog).getByRole('button', { name: 'Export' });
  expect(button.hasAttribute('disabled')).toBe(true);
  fireEvent.click(button);
  expect(exportDocumentsAsZip).not.toHaveBeenCalled();
});

test('a server rejection for an unfinished document names it with the reason', async () => {
  // the library still showed it as completed when the export was requested.
  state.documents = DOCS;
  vi.mocked(exportDocumentsAsZip).mockRejectedValueOnce(
    rejection(409, {
      detail:
        '1 selected document has not finished processing, so it cannot be exported yet.',
      code: 'DOCUMENTS_NOT_PROCESSED',
      documents: [
        {
          document_id: 'b',
          filename: 'report-b.pdf',
          status: 'processing',
          reason: 'Still being processed',
        },
      ],
    })
  );
  render(<DocumentLibrary />);
  select('report-a.pdf', 'report-b.pdf');

  const dialog = await openExportDialog();
  fireEvent.click(
    within(dialog).getByRole('button', { name: 'Export 2 documents' })
  );

  const alert = await within(dialog).findByRole('alert');
  expect(alert.textContent).toMatch(/has not finished processing/);
  const list = within(dialog).getByRole('list', {
    name: 'Documents that cannot be exported',
  });
  expect(within(list).getByRole('listitem').textContent).toBe(
    'report-b.pdf: Still being processed'
  );

  // trying again exports what can be exported.
  vi.mocked(exportDocumentsAsZip).mockResolvedValueOnce();
  fireEvent.click(
    within(dialog).getByRole('button', { name: 'Export 1 document' })
  );
  await vi.waitFor(() =>
    expect(exportDocumentsAsZip).toHaveBeenLastCalledWith(['a'], 'markdown')
  );
});

test('a failed export shows the error and keeps the dialog and selection', async () => {
  state.documents = DOCS;
  vi.mocked(exportDocumentsAsZip).mockRejectedValue(
    rejection(413, {
      detail:
        'The selected documents are too large to export together (the limit is 200 MB of exported content). Select fewer documents and try again.',
      code: 'BULK_EXPORT_TOO_LARGE',
      documents: [],
    })
  );
  render(<DocumentLibrary />);
  select('report-a.pdf', 'report-b.pdf');

  const dialog = await openExportDialog();
  fireEvent.click(
    within(dialog).getByRole('button', { name: 'Export 2 documents' })
  );

  const alert = await within(dialog).findByRole('alert');
  expect(alert.textContent).toMatch(/too large to export together/);
  // nothing was downloaded; the user can change the selection or try again.
  expect(screen.getByRole('dialog')).toBeTruthy();
  expect(screen.getByText('2 documents selected')).toBeTruthy();
  expect(
    within(dialog)
      .getByRole('button', { name: 'Export 2 documents' })
      .hasAttribute('disabled')
  ).toBe(false);
});

test('an unexpected failure shows a generic message, never raw error text', async () => {
  state.documents = DOCS;
  vi.mocked(exportDocumentsAsZip).mockRejectedValue(
    new Error('ECONNRESET at socket.js:42')
  );
  render(<DocumentLibrary />);
  select('report-a.pdf');

  const dialog = await openExportDialog();
  fireEvent.click(
    within(dialog).getByRole('button', { name: 'Export 1 document' })
  );

  const alert = await within(dialog).findByRole('alert');
  expect(alert.textContent).toBe('Something went wrong. Please try again.');
  expect(dialog.textContent).not.toMatch(/ECONNRESET/);
});

test('a document that is gone asks the user to reselect and refreshes the library', async () => {
  // e.g. report-b.pdf was moved to trash in another tab.
  state.documents = DOCS;
  vi.mocked(exportDocumentsAsZip).mockRejectedValue(
    rejection(404, {
      detail: 'One or more of the selected documents could not be found.',
      code: 'DOCUMENTS_NOT_FOUND',
      documents: [],
    })
  );
  render(<DocumentLibrary />);
  select('report-a.pdf', 'report-b.pdf');

  const dialog = await openExportDialog();
  fireEvent.click(
    within(dialog).getByRole('button', { name: 'Export 2 documents' })
  );

  const alert = await within(dialog).findByRole('alert');
  expect(alert.textContent).toMatch(
    /A selected document is no longer available/
  );
  expect(alert.textContent).toMatch(/select the documents again/);
  // which document it was is never said.
  expect(alert.textContent).not.toMatch(/report-a|report-b/);
  // the library is loaded again and the stale selection is dropped.
  expect(state.reload).toHaveBeenCalledTimes(1);
  expect(screen.queryByText('2 documents selected')).toBeNull();
  // the same stale list cannot be sent again.
  expect(
    within(dialog)
      .getByRole('button', { name: 'Export' })
      .hasAttribute('disabled')
  ).toBe(true);
  expect(exportDocumentsAsZip).toHaveBeenCalledTimes(1);

  fireEvent.click(within(dialog).getByRole('button', { name: 'Close' }));
  await vi.waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
});

test('choosing CSV says that documents without tables export as empty files', async () => {
  state.documents = DOCS;
  render(<DocumentLibrary />);
  select('report-a.pdf');

  const dialog = await openExportDialog();
  expect(within(dialog).queryByText(/CSV contains tables only/)).toBeNull();

  fireEvent.click(within(dialog).getByLabelText('Tables (.csv)'));

  expect(
    within(dialog).getByText(
      /A document without tables is still\s+included, as an empty file/
    )
  ).toBeTruthy();
});

test('a selected document removed by a refresh is reported, not silently left out', async () => {
  state.documents = DOCS;
  const { rerender } = render(<DocumentLibrary />);
  select('report-a.pdf', 'report-b.pdf');

  // report-b.pdf was deleted in another tab and a poll has dropped its row.
  state.documents = DOCS.filter((doc) => doc.id !== 'b');
  rerender(<DocumentLibrary />);

  const dialog = await openExportDialog();

  // still the two that were selected, not a quiet export of one.
  expect(
    within(dialog).getByRole('heading', { name: 'Export 2 documents' })
  ).toBeTruthy();
  const alert = within(dialog).getByRole('alert');
  expect(alert.textContent).toMatch(
    /A selected document is no longer available/
  );
  expect(alert.textContent).not.toMatch(/report-a|report-b/);
  const button = within(dialog).getByRole('button', { name: 'Export' });
  expect(button.hasAttribute('disabled')).toBe(true);
  fireEvent.click(button);
  expect(exportDocumentsAsZip).not.toHaveBeenCalled();
  // the library is loaded again and the stale selection is dropped, once.
  expect(state.reload).toHaveBeenCalledTimes(1);
  expect(screen.queryByText('2 documents selected')).toBeNull();

  fireEvent.click(within(dialog).getByRole('button', { name: 'Close' }));
  await vi.waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
});

test('Export selected still answers when every selected document is gone', async () => {
  state.documents = DOCS;
  const { rerender } = render(<DocumentLibrary />);
  select('report-a.pdf');

  state.documents = DOCS.filter((doc) => doc.id !== 'a');
  rerender(<DocumentLibrary />);
  expect(screen.getByText('1 document selected')).toBeTruthy();

  // the button used to do nothing here.
  const dialog = await openExportDialog();

  expect(within(dialog).getByRole('alert').textContent).toMatch(
    /A selected document is no longer available/
  );
  expect(
    within(dialog)
      .getByRole('button', { name: 'Export' })
      .hasAttribute('disabled')
  ).toBe(true);
  expect(exportDocumentsAsZip).not.toHaveBeenCalled();
});

test('a document that finishes while the dialog is open becomes exportable', async () => {
  state.documents = DOCS;
  vi.mocked(exportDocumentsAsZip).mockResolvedValue();
  const { rerender } = render(<DocumentLibrary />);
  select('report-a.pdf', 'notes-d.pdf');

  const dialog = await openExportDialog();
  expect(
    within(dialog).getByRole('list', {
      name: 'Documents that cannot be exported',
    }).textContent
  ).toBe('notes-d.pdf: Waiting to be processed');
  expect(
    within(dialog).getByRole('button', { name: 'Export 1 document' })
  ).toBeTruthy();

  // the library's poll picks up that notes-d.pdf is now being processed...
  state.documents = DOCS.map((doc) =>
    doc.id === 'd' ? { ...doc, status: 'processing' } : doc
  );
  rerender(<DocumentLibrary />);
  expect(
    within(dialog).getByRole('list', {
      name: 'Documents that cannot be exported',
    }).textContent
  ).toBe('notes-d.pdf: Still being processed');

  // ...and then that it has finished.
  state.documents = DOCS.map((doc) =>
    doc.id === 'd' ? { ...doc, status: 'completed' } : doc
  );
  rerender(<DocumentLibrary />);

  expect(
    within(dialog).queryByRole('list', {
      name: 'Documents that cannot be exported',
    })
  ).toBeNull();
  fireEvent.click(
    within(dialog).getByRole('button', { name: 'Export 2 documents' })
  );
  await vi.waitFor(() =>
    expect(exportDocumentsAsZip).toHaveBeenCalledWith(['a', 'd'], 'markdown')
  );
});

test('a document that disappears while the dialog is open stops the export', async () => {
  state.documents = DOCS;
  const { rerender } = render(<DocumentLibrary />);
  select('report-a.pdf', 'report-b.pdf');

  const dialog = await openExportDialog();
  expect(within(dialog).queryByRole('alert')).toBeNull();

  state.documents = DOCS.filter((doc) => doc.id !== 'b');
  rerender(<DocumentLibrary />);

  expect((await within(dialog).findByRole('alert')).textContent).toMatch(
    /A selected document is no longer available/
  );
  expect(
    within(dialog)
      .getByRole('button', { name: 'Export' })
      .hasAttribute('disabled')
  ).toBe(true);
  expect(exportDocumentsAsZip).not.toHaveBeenCalled();
  expect(state.reload).toHaveBeenCalledTimes(1);
});

/** The server's 409 naming report-b.pdf as still being processed. */
function refusalOfB() {
  return rejection(409, {
    detail:
      '1 selected document has not finished processing, so it cannot be exported yet.',
    code: 'DOCUMENTS_NOT_PROCESSED',
    documents: [
      {
        document_id: 'b',
        filename: 'report-b.pdf',
        status: 'processing',
        reason: 'Still being processed',
      },
    ],
  });
}

test('a refusal for an unfinished document reloads the library', async () => {
  // the library showed report-b.pdf as completed, so it is not polling.
  state.documents = DOCS;
  vi.mocked(exportDocumentsAsZip).mockRejectedValueOnce(refusalOfB());
  render(<DocumentLibrary />);
  select('report-a.pdf', 'report-b.pdf');
  const dialog = await openExportDialog();
  expect(state.reload).not.toHaveBeenCalled();

  fireEvent.click(
    within(dialog).getByRole('button', { name: 'Export 2 documents' })
  );

  await within(dialog).findByRole('list', {
    name: 'Documents that cannot be exported',
  });
  expect(state.reload).toHaveBeenCalledTimes(1);
  // the selection is kept: nothing is gone, one document is just not ready.
  expect(screen.getByText('2 documents selected')).toBeTruthy();
});

test('after a refusal, a fresh library that already says completed allows the export again', async () => {
  // the reprocess finished between the refusal and the reload, so the fresh
  // list says exactly what the stale one did. Export must not stay disabled.
  state.documents = DOCS;
  vi.mocked(exportDocumentsAsZip).mockRejectedValueOnce(refusalOfB());
  const { rerender } = render(<DocumentLibrary />);
  select('report-b.pdf');
  const dialog = await openExportDialog();
  fireEvent.click(
    within(dialog).getByRole('button', { name: 'Export 1 document' })
  );
  await within(dialog).findByRole('list', {
    name: 'Documents that cannot be exported',
  });
  expect(
    within(dialog)
      .getByRole('button', { name: 'Export' })
      .hasAttribute('disabled')
  ).toBe(true);

  // the reload answers: same statuses, new response.
  state.documents = DOCS.map((doc) => ({ ...doc }));
  rerender(<DocumentLibrary />);

  expect(
    within(dialog).queryByRole('list', {
      name: 'Documents that cannot be exported',
    })
  ).toBeNull();
  vi.mocked(exportDocumentsAsZip).mockResolvedValueOnce();
  fireEvent.click(
    within(dialog).getByRole('button', { name: 'Export 1 document' })
  );
  await vi.waitFor(() =>
    expect(exportDocumentsAsZip).toHaveBeenLastCalledWith(['b'], 'markdown')
  );
});

test('after a refusal, a fresh library that says processing keeps it out until it finishes', async () => {
  state.documents = DOCS;
  vi.mocked(exportDocumentsAsZip).mockRejectedValueOnce(refusalOfB());
  const { rerender } = render(<DocumentLibrary />);
  select('report-a.pdf', 'report-b.pdf');
  const dialog = await openExportDialog();
  fireEvent.click(
    within(dialog).getByRole('button', { name: 'Export 2 documents' })
  );
  await within(dialog).findByRole('list', {
    name: 'Documents that cannot be exported',
  });

  state.documents = DOCS.map((doc) =>
    doc.id === 'b' ? { ...doc, status: 'processing' } : doc
  );
  rerender(<DocumentLibrary />);
  expect(
    within(dialog).getByRole('list', {
      name: 'Documents that cannot be exported',
    }).textContent
  ).toBe('report-b.pdf: Still being processed');
  expect(
    within(dialog).getByRole('button', { name: 'Export 1 document' })
  ).toBeTruthy();

  state.documents = DOCS.map((doc) => ({ ...doc }));
  rerender(<DocumentLibrary />);
  expect(
    within(dialog).getByRole('button', { name: 'Export 2 documents' })
  ).toBeTruthy();
});

test('a stale selection replaces an older error instead of hiding behind it', async () => {
  state.documents = DOCS;
  vi.mocked(exportDocumentsAsZip).mockRejectedValue(
    rejection(413, {
      detail:
        'The selected documents are too large to export together (the limit is 200 MB of exported content). Select fewer documents and try again.',
      code: 'BULK_EXPORT_TOO_LARGE',
      documents: [],
    })
  );
  const { rerender } = render(<DocumentLibrary />);
  select('report-a.pdf', 'report-b.pdf');
  const dialog = await openExportDialog();
  fireEvent.click(
    within(dialog).getByRole('button', { name: 'Export 2 documents' })
  );
  expect((await within(dialog).findByRole('alert')).textContent).toMatch(
    /too large to export together/
  );

  // then report-b.pdf disappears from the library.
  state.documents = DOCS.filter((doc) => doc.id !== 'b');
  rerender(<DocumentLibrary />);

  const alerts = within(dialog).getAllByRole('alert');
  expect(alerts).toHaveLength(1);
  expect(alerts[0].textContent).toMatch(
    /A selected document is no longer available/
  );
  expect(alerts[0].textContent).not.toMatch(/too large/);
});

test('documents shared with the user are left out and the dialog says why', async () => {
  state.documents = [
    { ...makeDoc('a', 'report-a.pdf', 'completed'), owner_id: 'me' },
    {
      ...makeDoc('s', 'their-plan.pdf', 'completed'),
      owner_id: 'someone-else',
    },
    {
      ...makeDoc('t', 'their-draft.pdf', 'processing'),
      owner_id: 'someone-else',
    },
  ];
  vi.mocked(exportDocumentsAsZip).mockResolvedValue();
  render(<DocumentLibrary />);
  select('report-a.pdf', 'their-plan.pdf', 'their-draft.pdf');

  const dialog = await openExportDialog();

  expect(
    within(dialog).getByText(
      /Only your own documents can be exported together\. 2 selected documents shared with you will be left out; they can still be exported one at a time/
    )
  ).toBeTruthy();
  expect(
    within(
      within(dialog).getByRole('list', {
        name: 'Shared documents that cannot be exported together',
      })
    )
      .getAllByRole('listitem')
      .map((item) => item.textContent)
  ).toEqual(['their-plan.pdf', 'their-draft.pdf']);
  // a shared document is not also listed as unfinished.
  expect(
    within(dialog).queryByRole('list', {
      name: 'Documents that cannot be exported',
    })
  ).toBeNull();

  fireEvent.click(
    within(dialog).getByRole('button', { name: 'Export 1 document' })
  );
  await vi.waitFor(() =>
    expect(exportDocumentsAsZip).toHaveBeenCalledWith(['a'], 'markdown')
  );
});

test('a selection of only shared documents cannot be exported, and says why', async () => {
  state.documents = [
    {
      ...makeDoc('s', 'their-plan.pdf', 'completed'),
      owner_id: 'someone-else',
    },
  ];
  render(<DocumentLibrary />);
  select('their-plan.pdf');

  const dialog = await openExportDialog();

  expect(
    within(dialog).getByText(
      /1 selected document shared with you will be left out; it can still be exported one at a time/
    )
  ).toBeTruthy();
  const button = within(dialog).getByRole('button', { name: 'Export' });
  expect(button.hasAttribute('disabled')).toBe(true);
  fireEvent.click(button);
  expect(exportDocumentsAsZip).not.toHaveBeenCalled();
});

function selectAll() {
  return screen.getByRole('checkbox', { name: 'Select all documents' });
}

function search(text: string) {
  fireEvent.change(screen.getByPlaceholderText('Search documents…'), {
    target: { value: text },
  });
}

test('the header checkbox reflects the rows on screen, not the size of the selection', () => {
  state.documents = DOCS;
  render(<DocumentLibrary />);
  select('report-a.pdf');

  // one row selected, then a filter that shows one different row.
  search('report-b');

  expect(
    screen.queryByRole('checkbox', { name: 'Select report-a.pdf' })
  ).toBeNull();
  expect(selectAll().getAttribute('aria-checked')).toBe('false');

  // selecting the visible row makes it "all", and the hidden one stays.
  fireEvent.click(selectAll());
  expect(selectAll().getAttribute('aria-checked')).toBe('true');
  expect(screen.getByText('2 documents selected')).toBeTruthy();

  // clearing it only clears what is on screen.
  fireEvent.click(selectAll());
  expect(selectAll().getAttribute('aria-checked')).toBe('false');
  expect(screen.getByText('1 document selected')).toBeTruthy();

  search('report');
  expect(selectAll().getAttribute('aria-checked')).toBe('mixed');
  expect(
    screen
      .getByRole('checkbox', { name: 'Select report-a.pdf' })
      .getAttribute('aria-checked')
  ).toBe('true');
});

test('the export dialog names selected documents the filter is hiding', async () => {
  state.documents = DOCS;
  vi.mocked(exportDocumentsAsZip).mockResolvedValue();
  render(<DocumentLibrary />);
  select('report-a.pdf');
  search('report-b');
  select('report-b.pdf');

  const dialog = await openExportDialog();

  expect(
    within(dialog).getByText(
      /1 selected document not shown by the current folder or filter will also be exported/
    )
  ).toBeTruthy();
  expect(
    within(dialog).getByRole('list', {
      name: 'Selected documents that are not shown',
    }).textContent
  ).toBe('report-a.pdf');

  fireEvent.click(
    within(dialog).getByRole('button', { name: 'Export 2 documents' })
  );
  await vi.waitFor(() =>
    expect(exportDocumentsAsZip).toHaveBeenCalledWith(['a', 'b'], 'markdown')
  );
});

test('nothing is said about hidden documents when the whole selection is on screen', async () => {
  state.documents = DOCS;
  render(<DocumentLibrary />);
  select('report-a.pdf', 'report-b.pdf');

  const dialog = await openExportDialog();

  expect(
    within(dialog).queryByRole('list', {
      name: 'Selected documents that are not shown',
    })
  ).toBeNull();
});
