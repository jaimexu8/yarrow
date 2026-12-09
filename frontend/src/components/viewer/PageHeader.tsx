import { cn } from '@/lib/cn';
import { warningDetail, warningLabel } from '@/lib/warnings';
import { PageStatusBadge } from './PageStatusBadge';
import { useViewer } from './ViewerContext';

export function PageHeader({
  pageNumber,
  headingId,
  as: Heading = 'h3',
  className,
}: {
  pageNumber: number;
  headingId?: string;
  as?: 'h2' | 'h3';
  className?: string;
}) {
  const { pageStates, tree } = useViewer();
  const warnings =
    tree?.pages.find((page) => page.page_number === pageNumber)?.warnings ?? [];
  return (
    <div
      className={cn(
        'not-prose flex items-center justify-between gap-3',
        className
      )}
    >
      <Heading
        id={headingId}
        className="m-0 text-xs font-medium tracking-wide text-slate-500 uppercase"
      >
        Page {pageNumber}
      </Heading>
      <div className="flex min-w-0 flex-wrap items-center justify-end gap-1.5">
        {warnings.length > 0 && (
          <ul
            aria-label={`Page ${pageNumber} warnings`}
            className="m-0 flex list-none flex-wrap justify-end gap-1.5 p-0"
          >
            {warnings.map((warning, index) => (
              <li
                key={index}
                title={warningDetail(warning.message)}
                className="m-0 rounded-full bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-900 ring-1 ring-amber-200 ring-inset"
              >
                {warningLabel(warning.message)}
              </li>
            ))}
          </ul>
        )}
        <PageStatusBadge status={pageStates.get(pageNumber)?.status ?? null} />
      </div>
    </div>
  );
}
