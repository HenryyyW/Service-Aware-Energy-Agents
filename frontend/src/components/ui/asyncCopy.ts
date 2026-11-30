/**
 * Canonical async copy — Stage 1 content spec §1.2.
 *
 * Kept in its own module so the state components only export components
 * (React Fast Refresh) and so every page imports the same sentences.
 */

/** A request that has not answered after this long is reported as slow (§1.2). */
export const SLOW_AFTER_MS = 10_000;

/** Canonical copy. Kept in one place so no page can drift from it. */
export const ASYNC_COPY = {
  slow: 'Still loading — this is taking longer than expected.',
  preview:
    'Preview data — sample records shown for layout review. Not wired to live records yet.',
} as const;
