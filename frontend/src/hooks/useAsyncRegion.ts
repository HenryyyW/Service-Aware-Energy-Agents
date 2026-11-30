/**
 * Per-region async state machine — Stage 1 content spec §1.
 *
 * Every data region on a page gets its own instance, so a failure in one
 * region (a KPI strip, a table) never blanks the rest of the page.
 *
 * Behaviour:
 *  - `loading` → `slow` after 10 s (canonical copy + manual Retry);
 *  - there is NO automatic retry — the operator decides;
 *  - `reload()` re-runs the loader and keeps the page's filter/sort/scroll
 *    state, because that state lives in the page, not in the hook;
 *  - the same error in the same region raises exactly one toast; the toast is
 *    raised again only after the region recovered (a genuinely new incident).
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { SLOW_AFTER_MS } from '../components/ui/asyncCopy';
import type { ErrorCopy } from '../components/ui/AsyncStates';

export type RegionStatus = 'loading' | 'slow' | 'success' | 'empty' | 'error';

export interface AsyncRegionOptions<T> {
  /** Identifies the region in logs and in the toast de-duplication. */
  regionKey: string;
  /** Authored error copy — what happened, why, what to do next. */
  errorCopy: ErrorCopy;
  /** Decides whether a successful load is an empty result. */
  isEmpty?: (data: T) => boolean;
  /** Called once per distinct error (used to raise the toast). */
  onError?: (copy: ErrorCopy) => void;
  /** How long the request may take before the region becomes "slow". */
  slowAfterMs?: number;
  /** Re-run the loader when one of these changes (e.g. a route id). */
  deps?: React.DependencyList;
}

export interface AsyncRegionState<T> {
  status: RegionStatus;
  data: T | null;
  error: unknown;
  /** Re-run the loader; the page's filters and scroll position are kept. */
  reload: () => void;
}

export function useAsyncRegion<T>(
  loader: () => Promise<T>,
  options: AsyncRegionOptions<T>,
): AsyncRegionState<T> {
  const {
    regionKey,
    errorCopy,
    isEmpty,
    onError,
    slowAfterMs = SLOW_AFTER_MS,
    deps = [],
  } = options;

  const [status, setStatus] = useState<RegionStatus>('loading');
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [nonce, setNonce] = useState(0);

  // The loader is usually an inline arrow function; keeping it in a ref stops
  // a new identity on every render from re-triggering the request.
  const loaderRef = useRef(loader);
  loaderRef.current = loader;

  const optionsRef = useRef({ errorCopy, isEmpty, onError });
  optionsRef.current = { errorCopy, isEmpty, onError };

  // One toast per region per distinct error; reset when the region recovers.
  const toastedErrorRef = useRef<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setStatus('loading');
    setError(null);

    const slowTimer = setTimeout(() => {
      if (!cancelled) setStatus((current) => (current === 'loading' ? 'slow' : current));
    }, slowAfterMs);

    loaderRef
      .current()
      .then((result) => {
        if (cancelled) return;
        setData(result);
        setError(null);
        toastedErrorRef.current = null;
        const empty = optionsRef.current.isEmpty?.(result) ?? false;
        setStatus(empty ? 'empty' : 'success');
      })
      .catch((err) => {
        if (cancelled) return;
        setError(err);
        setStatus('error');
        const signature = `${regionKey}:${optionsRef.current.errorCopy.title}`;
        if (toastedErrorRef.current !== signature) {
          toastedErrorRef.current = signature;
          optionsRef.current.onError?.(optionsRef.current.errorCopy);
        }
      })
      .finally(() => clearTimeout(slowTimer));

    return () => {
      cancelled = true;
      clearTimeout(slowTimer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nonce, slowAfterMs, ...deps]);

  const reload = useCallback(() => setNonce((n) => n + 1), []);

  return { status, data, error, reload };
}
