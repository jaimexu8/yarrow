import { beforeEach, describe, expect, it, vi } from 'vitest';
import api from './api';
import { findInDocument } from './documentSearch';

vi.mock('./api', () => ({
  default: {
    get: vi.fn(),
  },
}));

describe('findInDocument', () => {
  beforeEach(() => {
    vi.mocked(api.get).mockReset();
  });

  it('returns an empty list for a blank query without calling the API', async () => {
    await expect(findInDocument('doc-1', '  ')).resolves.toEqual([]);
    expect(api.get).not.toHaveBeenCalled();
  });

  it('maps backend matches into document hits', async () => {
    vi.mocked(api.get).mockResolvedValue({
      data: {
        matches: [
          { region_id: 'r1', page_number: 1 },
          { region_id: 'r2', page_number: 3 },
        ],
        pages: [1, 3],
      },
    });

    await expect(findInDocument('doc-1', 'quarterly')).resolves.toEqual([
      { regionId: 'r1', pageNumber: 1 },
      { regionId: 'r2', pageNumber: 3 },
    ]);
    expect(api.get).toHaveBeenCalledWith('/api/v1/documents/doc-1/search', {
      params: { q: 'quarterly' },
    });
  });
});
