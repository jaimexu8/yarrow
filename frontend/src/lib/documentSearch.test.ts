import { describe, expect, it } from 'vitest';
import { findInDocument } from './documentSearch';
import type { DocumentTree, PageNode, RegionNode } from './viewer';

function region(
  overrides: Partial<RegionNode> & Pick<RegionNode, 'id' | 'text'>
): RegionNode {
  return {
    page_number: 1,
    reading_order: 0,
    region_type: 'paragraph',
    bbox: { x0: 0, y0: 0, x1: 1, y1: 1 },
    confidence: 0.9,
    text_confidence: 0.9,
    table_id: null,
    region_table_id: null,
    is_first_table_part: false,
    image_key: null,
    caption: null,
    is_artifact: false,
    ...overrides,
  };
}

function tree(regions: RegionNode[]): DocumentTree {
  const page: PageNode = {
    page_number: 1,
    width: 100,
    height: 100,
    status: 'completed',
    error_message: null,
    image_key: null,
    has_thumbnail: false,
    regions,
    warnings: [],
  };
  return {
    schema_version: 1,
    generated_at: '2026-01-01T00:00:00Z',
    document: {
      id: 'doc',
      filename: 'doc.pdf',
      status: 'completed',
      page_count: 1,
    },
    pages_included: [1],
    pages: [page],
    tables: [],
    stats: {
      page_count: 1,
      high_confidence_page_count: 1,
      region_count: regions.length,
      table_count: 0,
      stitched_table_count: 0,
      warning_count: 0,
    },
    can_edit: true,
  } as unknown as DocumentTree;
}

describe('findInDocument', () => {
  it('skips page artifacts by default', () => {
    const hits = findInDocument(
      tree([
        region({
          id: 'header',
          text: 'Acme confidential',
          region_type: 'header',
          is_artifact: true,
        }),
        region({ id: 'body', text: 'Acme body copy', reading_order: 1 }),
      ]),
      'Acme'
    );
    expect(hits).toEqual([{ regionId: 'body', pageNumber: 1 }]);
  });
});
