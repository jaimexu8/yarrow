import api from './api';

export type TableCellMatch = {
  table_id: string;
  region_table_id: string;
  cell_id: string;
  row: number;
  col: number;
  row_span: number;
  col_span: number;
  is_header: boolean;
  column_header: string | null;
};

export type SearchSnippet = {
  region_id: string;
  page_number: number;
  text: string;
  match_start: number;
  match_end: number;
  edited?: boolean;
  source: 'text' | 'table_cell';
  table_cell: TableCellMatch | null;
};

export type SearchHit = {
  id: string;
  filename: string;
  snippets: SearchSnippet[];
};

export type SearchSort = 'date' | 'name';

export type SearchScope = 'all' | 'text' | 'tables';

export type ConfidenceQueryGroup = {
  combinator: 'and' | 'or';
  rules: Array<ConfidenceQueryGroup | ConfidenceQueryRule>;
  not?: boolean;
};

export type ConfidenceQueryRule = {
  field: 'confidence';
  operator: '=' | '!=' | '<' | '>' | '<=' | '>=';
  value: number;
  valueSource: 'value';
};

const CONFIDENCE_OPERATORS = new Set<ConfidenceQueryRule['operator']>([
  '=',
  '!=',
  '<',
  '>',
  '<=',
  '>=',
]);

function serializeConfidenceGroup(
  query: Record<string, unknown>
): ConfidenceQueryGroup | null {
  const { combinator, rules: queryRules, not } = query;
  if (combinator !== 'and' && combinator !== 'or') return null;
  if (!Array.isArray(queryRules)) return null;

  const rules: Array<ConfidenceQueryGroup | ConfidenceQueryRule> = [];
  for (const item of queryRules) {
    if (typeof item !== 'object' || item === null) continue;
    const rule = item as Record<string, unknown>;
    if (Array.isArray(rule.rules)) {
      const nested = serializeConfidenceGroup(rule);
      if (nested?.rules.length) rules.push(nested);
      continue;
    }
    if (
      rule.field !== 'confidence' ||
      typeof rule.operator !== 'string' ||
      !CONFIDENCE_OPERATORS.has(
        rule.operator as ConfidenceQueryRule['operator']
      )
    ) {
      continue;
    }
    if (rule.value === '' || rule.value === null || rule.value === undefined) {
      continue;
    }
    const value = Number(rule.value);
    if (!Number.isFinite(value) || value < 0 || value > 1) continue;
    rules.push({
      field: 'confidence',
      operator: rule.operator as ConfidenceQueryRule['operator'],
      value,
      valueSource: 'value',
    });
  }

  if (!rules.length) return null;
  return {
    combinator,
    rules,
    ...(not === true ? { not: true } : {}),
  };
}

export function serializeConfidenceQuery(query: unknown): string | undefined {
  if (typeof query !== 'object' || query === null) return undefined;
  const group = serializeConfidenceGroup(query as Record<string, unknown>);
  return group ? JSON.stringify(group) : undefined;
}

export type SearchFilters = {
  /** UTC calendar date, YYYY-MM-DD. Documents uploaded on or after this day. */
  dateFrom?: string;
  /** UTC calendar date, YYYY-MM-DD. Includes the whole day. */
  dateTo?: string;
  /** MIME type stored on the document, e.g. application/pdf. */
  fileType?: string;
  /** JSON-encoded confidence rules exported from the advanced query builder. */
  confidenceQuery?: string;
  /** date = newest first. name = a-z. omitted means date. */
  sort?: SearchSort;
  scope?: SearchScope;
};

export async function searchDocuments(
  q: string,
  filters?: SearchFilters
): Promise<SearchHit[]> {
  const params: Record<string, string> = { q };
  if (filters?.dateFrom) params.date_from = filters.dateFrom;
  if (filters?.dateTo) params.date_to = filters.dateTo;
  if (filters?.fileType) params.file_type = filters.fileType;
  if (filters?.confidenceQuery)
    params.confidence_query = filters.confidenceQuery;
  if (filters?.sort) params.sort = filters.sort;
  if (filters?.scope) params.scope = filters.scope;
  const res = await api.get<SearchHit[]>('/api/v1/search/', { params });
  return res.data;
}

/**
 * the single term to send to the viewer for highlighting.
 * It must match the first term of the parsed query (the snippet span is built
 * from it): a leading quoted phrase, whitespace-normalised, or otherwise the
 * first word. Empty when there is nothing usable.
 */
export function viewerHighlightTerm(q: string): string {
  const raw = (q ?? '').trim();
  if (!raw) return '';
  if (raw.startsWith('"')) {
    const end = raw.indexOf('"', 1);
    const phrase = (end === -1 ? raw.slice(1) : raw.slice(1, end))
      .split(/\s+/)
      .join(' ')
      .trim();
    return phrase;
  }
  return raw.split(/\s+/)[0] ?? '';
}

/**
 * true when a snippet's matched span differs from the query term it was
 * searched with, i.e. an OCR near match (e.g. query "2024" but the text is
 * "2O24", or a one-edit typo). Case- and internal-whitespace-insensitive, so
 * "Quarterly" vs "quarterly" and "quarterly  summary" vs "quarterly summary"
 * are not flagged.
 */
export function isApproxMatch(
  snippet: { text: string; match_start: number; match_end: number },
  term: string
): boolean {
  const norm = (s: string) => s.replace(/\s+/g, ' ').trim().toLowerCase();
  const termNorm = norm(term);
  if (!termNorm) return false;
  const matchedNorm = norm(
    snippet.text.slice(snippet.match_start, snippet.match_end)
  );
  return matchedNorm !== termNorm;
}
