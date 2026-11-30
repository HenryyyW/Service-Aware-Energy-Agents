/**
 * Canonical async state components — Stage 1 content spec §1.
 *
 * Rules enforced here (they are the reason this file exists):
 *  - every data region owns its own state machine; one region failing must
 *    never blank the page (`AsyncRegion`);
 *  - the loading skeleton has the SAME shape as the finished state, so the
 *    layout shift stays inside the CLS ≤ 0.1 budget;
 *  - a request that has not answered after 10 s becomes "slow": the canonical
 *    slow sentence plus a manual Retry — never an automatic retry;
 *  - error copy is authored (what happened + why + what to do next). The raw
 *    API message, HTTP status, stack trace and the word "Unknown" are never
 *    rendered;
 *  - a missing value is `no record` (see `utils/format`), never 0.
 */
import { clsx } from 'clsx';
import { Loader2, AlertCircle, CheckCircle, RefreshCw, Search, Plus, Info } from 'lucide-react';
import { Button } from './Button';
import { ASYNC_COPY } from './asyncCopy';

export type AsyncStatus = 'idle' | 'loading' | 'slow' | 'success' | 'error' | 'empty';

/**
 * Authored error copy. `title` is the canonical sentence (what happened and,
 * where the spec provides it, why). `reason` and `nextStep` are optional
 * additions for pages that can say more; they must stay human-readable.
 */
export interface ErrorCopy {
  title: string;
  reason?: string;
  nextStep?: string;
}

/** Deterministic skeleton widths — a random width changes on every render and
 *  moves the layout (CLS). The pattern is fixed, so the bars never resize. */
const SKELETON_WIDTHS = ['92%', '76%', '84%', '68%'];

function skeletonWidth(index: number): string {
  return SKELETON_WIDTHS[index % SKELETON_WIDTHS.length];
}

/**
 * Skeleton loader for content areas. Deterministic heights and widths so the
 * placeholder occupies the same box as the finished content.
 */
export function Skeleton({ className = '', rows = 3 }: { className?: string; rows?: number }) {
  return (
    <div className={clsx('space-y-3', className)} aria-hidden="true">
      {Array.from({ length: rows }).map((_, i) => (
        <div
          key={i}
          className="h-4 bg-surface-2 rounded animate-pulse"
          style={{ width: skeletonWidth(i) }}
        />
      ))}
    </div>
  );
}

/**
 * Skeleton for card grids — same box as a finished KPI card.
 */
export function CardSkeleton({ className = '', count = 4 }: { className?: string; count?: number }) {
  return (
    <div className={clsx('grid gap-4 sm:grid-cols-2 lg:grid-cols-4', className)} aria-hidden="true">
      {Array.from({ length: count }).map((_, i) => (
        <div key={i} className="glass-card p-4 animate-pulse space-y-3">
          <div className="h-4 bg-surface-2 rounded w-1/2" />
          <div className="h-7 bg-surface-2 rounded w-3/4" />
          <div className="h-4 bg-surface-2 rounded w-1/3" />
        </div>
      ))}
    </div>
  );
}

/**
 * Table skeleton — same number of rows and columns as the finished table.
 */
export function TableSkeleton({ className = '', rows = 5, cols = 4 }: { className?: string; rows?: number; cols?: number }) {
  return (
    <div className={clsx('overflow-x-auto', className)} aria-hidden="true">
      <table className="w-full">
        <thead>
          <tr>
            {Array.from({ length: cols }).map((_, i) => (
              <th key={i} className="text-left p-3 bg-surface-2 animate-pulse">
                <div className="h-4 bg-surface-2 rounded w-3/4" />
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {Array.from({ length: rows }).map((_, row) => (
            <tr key={row}>
              {Array.from({ length: cols }).map((_, col) => (
                <td key={col} className="p-3 animate-pulse">
                  <div className="h-4 bg-surface-2 rounded w-3/4" />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * Loading state for one region. `label` is the canonical "Loading {what}…"
 * sentence and is announced to assistive technology.
 */
export function LoadingState({
  label,
  skeleton,
  className = '',
}: {
  label: string;
  skeleton?: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={clsx('flex flex-col gap-3', className)} role="status" aria-live="polite">
      <span className="sr-only">{label}</span>
      {skeleton ?? (
        <div className="flex items-center gap-3">
          <Loader2 className="w-5 h-5 text-sun animate-spin" aria-hidden="true" />
          <span className="text-body text-text-muted">{label}</span>
        </div>
      )}
    </div>
  );
}

/**
 * Slow state: the request is still running after 10 s. The canonical sentence
 * is shown with a manual Retry — the page never retries on its own.
 */
export function SlowState({
  onRetry,
  className = '',
  retryLabel = 'Retry',
}: {
  onRetry?: () => void;
  className?: string;
  retryLabel?: string;
}) {
  return (
    <div className={clsx('flex flex-col gap-3', className)} role="status" aria-live="polite">
      <div className="flex items-center gap-3">
        <Loader2 className="w-5 h-5 text-sun animate-spin" aria-hidden="true" />
        <p className="text-body text-text">{ASYNC_COPY.slow}</p>
      </div>
      {onRetry && (
        <div>
          <Button variant="secondary" size="sm" onClick={onRetry}>
            <RefreshCw className="w-4 h-4 mr-1" aria-hidden="true" />
            {retryLabel}
          </Button>
        </div>
      )}
    </div>
  );
}

/**
 * Empty state component — the "nothing yet, here is the next step" copy.
 */
export function EmptyState({
  icon: Icon,
  title,
  description,
  action,
  className = '',
}: {
  icon?: React.ReactNode;
  title: string;
  description?: string;
  action?: { label: string; onClick: () => void };
  className?: string;
}) {
  return (
    <div className={clsx('flex flex-col items-center justify-center p-8 text-center', className)}>
      <div className="w-16 h-16 mx-auto mb-4 text-text-muted flex items-center justify-center">
        {Icon ?? <Search className="w-8 h-8" aria-hidden="true" />}
      </div>
      <h3 className="font-body font-medium text-body text-text mb-2">{title}</h3>
      {description && (
        <p className="text-caption text-text-muted max-w-sm mb-6">{description}</p>
      )}
      {action && (
        <Button variant="primary" size="sm" onClick={action.onClick}>
          <Plus className="w-4 h-4 mr-1" aria-hidden="true" />
          {action.label}
        </Button>
      )}
    </div>
  );
}

/**
 * Error state component.
 *
 * Only authored copy is rendered: the raw `Error.message` (which may carry an
 * HTTP status, an axios string or a stack trace) is never shown. The original
 * error stays in the console for the operator.
 */
export function ErrorState({
  title,
  reason,
  nextStep,
  onRetry,
  retryLabel = 'Retry',
  className = '',
}: {
  title: string;
  reason?: string;
  nextStep?: string;
  onRetry?: () => void;
  retryLabel?: string;
  className?: string;
}) {
  return (
    <div
      className={clsx('flex flex-col items-center justify-center p-8 text-center', className)}
      role="alert"
      // The error region itself is focusable (Stage 1 content spec §4.2), so a
      // keyboard or screen reader user can move the focus onto the message
      // instead of hunting for it.
      tabIndex={-1}
    >
      <AlertCircle className="w-12 h-12 mx-auto mb-4 text-violation" aria-hidden="true" />
      <h3 className="font-body font-medium text-body text-text mb-2">{title}</h3>
      {reason && <p className="text-caption text-text-muted max-w-sm mb-2">{reason}</p>}
      {nextStep && <p className="text-caption text-text-muted max-w-sm mb-6">{nextStep}</p>}
      {onRetry && (
        <Button variant="primary" size="sm" onClick={onRetry}>
          <RefreshCw className="w-4 h-4 mr-1" aria-hidden="true" />
          {retryLabel}
        </Button>
      )}
    </div>
  );
}

/**
 * Success state component
 */
export function SuccessState({
  title,
  description,
  onContinue
}: {
  title: string;
  description?: string;
  onContinue?: () => void;
}) {
  return (
    <div className="flex flex-col items-center justify-center p-8 text-center">
      <div className="w-16 h-16 mx-auto mb-4 rounded-full bg-energy/10 flex items-center justify-center">
        <CheckCircle className="w-8 h-8 text-energy" aria-hidden="true" />
      </div>
      <h3 className="font-body font-medium text-body text-text mb-2">{title}</h3>
      {description && <p className="text-caption text-text-muted max-w-sm mb-6">{description}</p>}
      {onContinue && (
        <Button variant="primary" size="sm" onClick={onContinue}>
          Continue
        </Button>
      )}
    </div>
  );
}

/**
 * Preview-data banner.
 *
 * Only rendered when the page is really showing sample records. The copy says
 * so explicitly so an operator can never mistake a layout sample for a record.
 */
export function PreviewDataBanner({
  className = '',
  children,
}: {
  className?: string;
  children?: React.ReactNode;
}) {
  return (
    <div
      className={clsx('p-3 bg-sun/10 border border-sun/30 rounded-lg', className)}
      role="note"
    >
      <p className="text-caption text-text">
        {ASYNC_COPY.preview}
        {children ? ` ${children}` : null}
      </p>
    </div>
  );
}

export interface AsyncRegionProps {
  status: AsyncStatus;
  /** Skeleton shown while loading — same shape as the finished region. */
  loading?: React.ReactNode;
  /** Canonical "Loading {what}…" sentence, announced to assistive tech. */
  loadingLabel?: string;
  error?: ErrorCopy;
  empty?: {
    icon?: React.ReactNode;
    title: string;
    description?: string;
    action?: { label: string; onClick: () => void };
  };
  onRetry?: () => void;
  retryLabel?: string;
  /** Render a compact notice instead of the full error block — used by a
   *  region that shares the page with other, still working, regions. */
  compactError?: boolean;
  children: React.ReactNode;
  className?: string;
}

/**
 * One data region with its own state machine.
 *
 * The region renders its own loading / slow / error / empty state; a failure
 * here never removes the other regions of the page.
 */
export function AsyncRegion({
  status,
  loading,
  loadingLabel = 'Loading…',
  error,
  empty,
  onRetry,
  retryLabel = 'Retry',
  compactError = false,
  children,
  className = '',
}: AsyncRegionProps) {
  if (status === 'loading') {
    return (
      <div className={className}>
        <LoadingState label={loadingLabel} skeleton={loading} />
      </div>
    );
  }

  if (status === 'slow') {
    return (
      <div className={className}>
        <SlowState onRetry={onRetry} retryLabel={retryLabel} />
      </div>
    );
  }

  if (status === 'error') {
    return (
      <div className={className}>
        {compactError ? (
          <InlineErrorNotice
            copy={error ?? { title: 'Could not load this section.' }}
            onRetry={onRetry}
          />
        ) : error ? (
          <ErrorState
            title={error.title}
            reason={error.reason}
            nextStep={error.nextStep}
            onRetry={onRetry}
            retryLabel={retryLabel}
          />
        ) : (
          <ErrorState title="Could not load this section." onRetry={onRetry} retryLabel={retryLabel} />
        )}
      </div>
    );
  }

  if (status === 'empty') {
    return (
      <div className={className}>
        <EmptyState
          icon={empty?.icon}
          title={empty?.title ?? 'No data available'}
          description={empty?.description}
          action={empty?.action}
        />
      </div>
    );
  }

  return <div className={className}>{children}</div>;
}

/**
 * Main async state wrapper component.
 *
 * Kept for callers that only need the simple four-state machine; new code
 * should prefer `AsyncRegion` (which also models the slow state).
 */
export function AsyncWrapper({
  children,
  status,
  error,
  onRetry,
  emptyConfig,
  loadingMessage = 'Loading…',
  className = ''
}: {
  children: React.ReactNode;
  status: AsyncStatus;
  error?: ErrorCopy;
  onRetry?: () => void;
  emptyConfig?: { icon?: React.ReactNode; title: string; description?: string; action?: { label: string; onClick: () => void } };
  loadingMessage?: string;
  className?: string;
}) {
  return (
    <AsyncRegion
      status={status}
      loadingLabel={loadingMessage}
      error={error}
      empty={emptyConfig}
      onRetry={onRetry}
      className={className}
    >
      {children}
    </AsyncRegion>
  );
}

/** Small inline notice used next to a region that failed but did not own the page. */
export function InlineErrorNotice({
  copy,
  onRetry,
  className = '',
}: {
  copy: ErrorCopy;
  onRetry?: () => void;
  className?: string;
}) {
  return (
    <div className={clsx('flex flex-col gap-2', className)} role="alert" tabIndex={-1}>
      <div className="flex items-start gap-2">
        <Info className="w-4 h-4 mt-0.5 text-violation shrink-0" aria-hidden="true" />
        <div className="flex flex-col gap-1">
          <p className="text-body-sm text-text">{copy.title}</p>
          {copy.reason && <p className="text-caption text-text-muted">{copy.reason}</p>}
          {copy.nextStep && <p className="text-caption text-text-muted">{copy.nextStep}</p>}
        </div>
      </div>
      {onRetry && (
        <div>
          <Button variant="secondary" size="sm" onClick={onRetry}>
            <RefreshCw className="w-4 h-4 mr-1" aria-hidden="true" />
            Retry
          </Button>
        </div>
      )}
    </div>
  );
}
