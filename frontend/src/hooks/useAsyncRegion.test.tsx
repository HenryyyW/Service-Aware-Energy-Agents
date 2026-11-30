import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { renderHook, act } from '@testing-library/react';
import { useAsyncRegion } from './useAsyncRegion';

/**
 * Stage 1 content spec §1 — one state machine per data region.
 */
describe('useAsyncRegion', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('turns slow after 10 s and never retries on its own', async () => {
    const loader = vi.fn(() => new Promise<string>(() => {}));
    const { result } = renderHook(() =>
      useAsyncRegion<string>(loader, {
        regionKey: 'test',
        errorCopy: { title: 'Could not load runs. The API is unreachable.' },
      }),
    );

    expect(result.current.status).toBe('loading');

    await act(async () => {
      vi.advanceTimersByTime(9_000);
    });
    expect(result.current.status).toBe('loading');

    await act(async () => {
      vi.advanceTimersByTime(2_000);
    });
    expect(result.current.status).toBe('slow');

    // No automatic retry: the loader ran exactly once.
    await act(async () => {
      vi.advanceTimersByTime(60_000);
    });
    expect(loader).toHaveBeenCalledTimes(1);
    expect(result.current.status).toBe('slow');
  });

  it('re-runs the loader only when the operator asks for it', async () => {
    const loader = vi.fn().mockResolvedValue('ok');
    const { result } = renderHook(() =>
      useAsyncRegion<string>(loader, {
        regionKey: 'test',
        errorCopy: { title: 'Could not load runs. The API is unreachable.' },
      }),
    );

    await act(async () => {
      await Promise.resolve();
    });
    expect(result.current.status).toBe('success');
    expect(loader).toHaveBeenCalledTimes(1);

    await act(async () => {
      result.current.reload();
    });
    expect(loader).toHaveBeenCalledTimes(2);
  });

  it('raises one toast per distinct error, and again after the region recovered', async () => {
    const onError = vi.fn();
    const loader = vi
      .fn()
      .mockRejectedValueOnce(new Error('HTTP 500 Internal Server Error'))
      .mockRejectedValueOnce(new Error('HTTP 500 Internal Server Error'))
      .mockResolvedValueOnce('ok')
      .mockRejectedValueOnce(new Error('HTTP 500 Internal Server Error'));

    const { result } = renderHook(() =>
      useAsyncRegion<string>(loader, {
        regionKey: 'test',
        errorCopy: { title: 'Could not load runs. The API is unreachable.' },
        onError,
      }),
    );

    await act(async () => {
      await Promise.resolve();
    });
    expect(result.current.status).toBe('error');
    expect(onError).toHaveBeenCalledTimes(1);

    // The same failure again (an operator pressed Retry): no second toast.
    await act(async () => {
      result.current.reload();
    });
    expect(onError).toHaveBeenCalledTimes(1);

    // The region recovered.
    await act(async () => {
      result.current.reload();
    });
    expect(result.current.status).toBe('success');

    // A new incident is announced again.
    await act(async () => {
      result.current.reload();
    });
    expect(result.current.status).toBe('error');
    expect(onError).toHaveBeenCalledTimes(2);
  });

  it('reports an empty result as its own state', async () => {
    const loader = vi.fn().mockResolvedValue([]);
    const { result } = renderHook(() =>
      useAsyncRegion<number[]>(loader, {
        regionKey: 'test',
        errorCopy: { title: 'Could not load runs. The API is unreachable.' },
        isEmpty: (data) => data.length === 0,
      }),
    );

    await act(async () => {
      await Promise.resolve();
    });
    expect(result.current.status).toBe('empty');
  });

  it('does not re-run when the loader identity changes on every render', async () => {
    const loader = vi.fn().mockResolvedValue('ok');
    const { rerender, result } = renderHook(
      ({ tick }: { tick: number }) =>
        useAsyncRegion<string>(
          () => {
            void tick;
            return loader();
          },
          {
            regionKey: 'test',
            errorCopy: { title: 'Could not load runs. The API is unreachable.' },
          },
        ),
      { initialProps: { tick: 0 } },
    );

    await act(async () => {
      await Promise.resolve();
    });
    expect(loader).toHaveBeenCalledTimes(1);

    await act(async () => {
      rerender({ tick: 1 });
    });
    expect(loader).toHaveBeenCalledTimes(1);
    expect(result.current.status).toBe('success');
  });
});
