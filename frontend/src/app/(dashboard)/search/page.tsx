'use client';

import Link from 'next/link';
import { useState, type FormEvent } from 'react';
import QueryBuilder, { type RuleGroupType } from 'react-querybuilder';
import { Alert } from '@/components/ui/Alert';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { Spinner } from '@/components/ui/Spinner';
import { toApiError } from '@/lib/errors';
import {
  documentHitHref,
  HighlightedText,
  tableCellHitHref,
} from '@/lib/highlight';
import { SavedSearches } from '@/components/search/SavedSearches';
import {
  searchDocuments,
  serializeConfidenceQuery,
  viewerHighlightTerm,
  isApproxMatch,
  type SearchFilters,
  type SearchHit,
  type SearchScope,
  type SearchSnippet,
} from '@/lib/search';

const DOCUMENT_TYPES = [
  { value: 'application/pdf', label: 'PDF' },
  { value: 'image/png', label: 'PNG' },
  { value: 'image/jpeg', label: 'JPEG' },
  { value: 'image/gif', label: 'GIF' },
];

const SEARCH_SCOPES: { value: SearchScope; label: string }[] = [
  { value: 'all', label: 'Text and tables' },
  { value: 'text', label: 'Text only' },
  { value: 'tables', label: 'Tables only' },
];

const CONFIDENCE_OPERATORS = [
  { name: '=', label: 'is' },
  { name: '!=', label: 'is not' },
  { name: '<', label: 'is less than' },
  { name: '<=', label: 'is at most' },
  { name: '>', label: 'is greater than' },
  { name: '>=', label: 'is at least' },
];

const CONFIDENCE_FIELDS = [
  {
    name: 'confidence',
    label: 'Confidence',
    datatype: 'number',
    inputType: 'number',
    operators: CONFIDENCE_OPERATORS,
  },
];

function isSearchScope(value: string): value is SearchScope {
  return SEARCH_SCOPES.some((scope) => scope.value === value);
}

function snippetHref(hitId: string, snippet: SearchSnippet, term: string) {
  if (snippet.table_cell) {
    return tableCellHitHref(
      hitId,
      snippet.page_number,
      snippet.region_id,
      snippet.table_cell.cell_id,
      term
    );
  }
  return documentHitHref(hitId, snippet.region_id, term);
}

export default function SearchPage() {
  const [query, setQuery] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [fileType, setFileType] = useState('');
  const [sort, setSort] = useState<'date' | 'name'>('date');
  const [scope, setScope] = useState<SearchScope>('all');
  const [confidenceQuery, setConfidenceQuery] = useState<RuleGroupType>({
    combinator: 'and',
    rules: [],
  });
  const [results, setResults] = useState<SearchHit[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submittedTerm, setSubmittedTerm] = useState('');

  function currentFilters(): SearchFilters {
    return {
      dateFrom: dateFrom || undefined,
      dateTo: dateTo || undefined,
      fileType: fileType || undefined,
      confidenceQuery: serializeConfidenceQuery(confidenceQuery),
      sort,
      scope,
    };
  }

  async function runSearch(nextQuery: string, nextFilters: SearchFilters) {
    setLoading(true);
    setError(null);
    try {
      const term = viewerHighlightTerm(nextQuery);
      setSubmittedTerm(term);
      setResults(await searchDocuments(nextQuery, nextFilters));
    } catch (err) {
      setResults(null);
      setError(toApiError(err).message);
    } finally {
      setLoading(false);
    }
  }

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await runSearch(query, currentFilters());
  }

  async function applySaved(nextQuery: string, nextFilters: SearchFilters) {
    setQuery(nextQuery);
    setDateFrom(nextFilters.dateFrom ?? '');
    setDateTo(nextFilters.dateTo ?? '');
    setFileType(nextFilters.fileType ?? '');
    setSort(nextFilters.sort === 'name' ? 'name' : 'date');
    setScope(
      nextFilters.scope === 'text' || nextFilters.scope === 'tables'
        ? nextFilters.scope
        : 'all'
    );
    if (nextFilters.confidenceQuery) {
      try {
        setConfidenceQuery(JSON.parse(nextFilters.confidenceQuery));
      } catch {
        setConfidenceQuery({ combinator: 'and', rules: [] });
      }
    } else {
      setConfidenceQuery({ combinator: 'and', rules: [] });
    }
    await runSearch(nextQuery, nextFilters);
  }

  return (
    <div className="space-y-8">
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
          Search
        </h1>
        <p className="text-sm text-slate-600">
          Find text in your processed documents. Leave the search box empty to
          browse by date or type.
        </p>
        <p className="text-xs text-slate-500">
          Wrap a phrase in double quotes to search for it exactly, e.g.
          &ldquo;quarterly summary&rdquo;. OCR near matches (1/l, 0/O, a small
          typo) still match.
        </p>
      </div>

      <form onSubmit={onSubmit} className="flex flex-col gap-3">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
          <div className="min-w-0 flex-1">
            <Input
              id="search-q"
              label="Search"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="a word from your documents"
              autoComplete="off"
            />
          </div>
          <Button type="submit" loading={loading} className="sm:w-auto">
            Search
          </Button>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <Input
            id="search-date-from"
            label="From date"
            type="date"
            value={dateFrom}
            onChange={(event) => setDateFrom(event.target.value)}
            max={dateTo || undefined}
            invalidMessage="Must be on or before the end date."
          />
          <Input
            id="search-date-to"
            label="To date"
            type="date"
            value={dateTo}
            onChange={(event) => setDateTo(event.target.value)}
            min={dateFrom || undefined}
            invalidMessage="Must be on or after the start date."
          />
          <Select
            id="search-type"
            label="Document type"
            value={fileType}
            onChange={(event) => setFileType(event.target.value)}
          >
            <option value="">Any type</option>
            {DOCUMENT_TYPES.map((type) => (
              <option key={type.value} value={type.value}>
                {type.label}
              </option>
            ))}
          </Select>
          <Select
            id="search-sort"
            label="Sort"
            value={sort}
            onChange={(event) =>
              setSort(event.target.value === 'name' ? 'name' : 'date')
            }
          >
            <option value="date">Date</option>
            <option value="name">Name</option>
          </Select>
          <Select
            id="search-scope"
            label="Search in"
            value={scope}
            onChange={(event) =>
              setScope(
                isSearchScope(event.target.value) ? event.target.value : 'all'
              )
            }
          >
            {SEARCH_SCOPES.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </Select>
        </div>
        <fieldset className="space-y-2 border-t border-slate-200 pt-4">
          <legend className="text-sm font-medium text-slate-800">
            Confidence filters
          </legend>
          <div className="confidence-query-builder">
            <QueryBuilder
              controlClassnames={{
                queryBuilder: 'p-2 bg-gray-50 rounded-lg',
                combinators: 'min-w-[80px]',
                fields: 'min-w-[220px]',
                operators: 'min-w-[140px]',
                value: 'min-w-[250px] flex-1',
              }}
              fields={CONFIDENCE_FIELDS}
              operators={CONFIDENCE_OPERATORS}
              query={confidenceQuery}
              onQueryChange={(nextQuery) =>
                setConfidenceQuery(nextQuery as RuleGroupType)
              }
            />
          </div>
        </fieldset>
      </form>

      <SavedSearches
        query={query}
        filters={currentFilters()}
        onApply={applySaved}
      />

      {error && <Alert>{error}</Alert>}

      {loading && (
        <div className="flex justify-center py-8 text-slate-500">
          <Spinner label="Searching" />
        </div>
      )}

      {!loading && results && results.length === 0 && (
        <p className="rounded-lg border border-dashed border-slate-300 px-4 py-6 text-center text-sm text-slate-600">
          No matching documents.
        </p>
      )}

      {!loading && results && results.length > 0 && (
        <ul className="space-y-4">
          {results.map((hit) => (
            <li
              key={hit.id}
              className="rounded-xl border border-slate-200 bg-white"
            >
              <p className="border-b border-slate-100 px-4 py-3 text-sm font-medium text-slate-900">
                {hit.filename}
              </p>
              {hit.snippets.length === 0 ? (
                <Link
                  href={`/documents/${hit.id}`}
                  className="block px-4 py-3 text-sm text-slate-600 underline-offset-4 hover:bg-slate-50 hover:underline"
                >
                  Open document
                </Link>
              ) : (
                <ul>
                  {hit.snippets.map((snippet) => (
                    <li
                      key={snippet.table_cell?.cell_id ?? snippet.region_id}
                      className="border-t border-slate-100 first:border-t-0"
                    >
                      <Link
                        href={snippetHref(hit.id, snippet, submittedTerm)}
                        className="block px-4 py-3 hover:bg-slate-50"
                      >
                        <p className="text-xs font-medium text-slate-500">
                          Page {snippet.page_number}
                          {snippet.table_cell && (
                            <>
                              <span className="ml-1.5 rounded bg-emerald-100 px-1.5 py-0.5 align-middle text-[10px] font-semibold uppercase tracking-wide text-emerald-800">
                                Table
                              </span>
                              <span className="ml-1.5">
                                Row {snippet.table_cell.row + 1}, Column{' '}
                                {snippet.table_cell.col + 1}
                                {snippet.table_cell.column_header &&
                                  ` · ${snippet.table_cell.column_header}`}
                              </span>
                            </>
                          )}
                          {isApproxMatch(snippet, submittedTerm) && (
                            <span
                              title="Approximate match: the text differs slightly from your search (e.g. an OCR error like 1/l or 0/O)"
                              className="ml-1.5 rounded bg-sky-100 px-1.5 py-0.5 align-middle text-[10px] font-semibold uppercase tracking-wide text-sky-800"
                            >
                              approx
                            </span>
                          )}
                          {snippet.edited && (
                            <span
                              title="This region was manually corrected"
                              className="ml-1.5 rounded bg-amber-100 px-1.5 py-0.5 align-middle text-[10px] font-semibold uppercase tracking-wide text-amber-800"
                            >
                              corrected
                            </span>
                          )}
                        </p>
                        <p className="mt-1 text-sm text-slate-800">
                          <HighlightedText
                            text={snippet.text}
                            matchStart={snippet.match_start}
                            matchEnd={snippet.match_end}
                          />
                        </p>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
