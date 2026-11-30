/**
 * Live-data freshness banner — Stage 1 content spec §1.2.
 *
 * Rules:
 *  - while the socket is open and the data is younger than 60 s, no banner;
 *  - when the data is older than 120 s, or the socket dropped, the banner
 *    reads `Live data paused — showing values as of {time}.`;
 *  - `{time}` is the absolute time plus the relative one (`14:02 (3 min ago)`);
 *  - `Reconnect` re-opens the socket in place — it never reloads the page, so
 *    the operator keeps their filters and scroll position;
 *  - when the live data comes back, a toast says `Live data resumed.`.
 */
import { useContext, useEffect, useRef, useState } from 'react';
import { clsx } from 'clsx';
import { WifiOff, RotateCcw } from 'lucide-react';
import { useWebSocketConnection } from '../../hooks/useWebSocket';
import { wsManager, STALE_BANNER_MS, STALE_WARNING_MS } from '../../api/client';
import { ToastContext } from './ToastContext';
import { Button } from './Button';
import { NO_RECORD, formatClockTime, formatRelativeTime } from '../../utils/format';

const STALE_BANNER_TEXT = 'Live data paused — showing values as of {time}.';
const RESUMED_TOAST = 'Live data resumed.';

function staleTimestamp(lastMessageTime: number | null): string {
  if (!lastMessageTime) return NO_RECORD;
  const iso = new Date(lastMessageTime).toISOString();
  return `${formatClockTime(iso)} (${formatRelativeTime(iso)})`;
}

/**
 * Stale data banner component that shows when the live data is paused or the
 * socket dropped.
 *
 * Pass `runId` to let the banner own the socket for that run; without it the
 * banner only observes the shared connection state.
 */
export function StaleDataBanner({
  className = '',
  runId,
  enabled = true,
}: {
  className?: string;
  /** When set, the banner opens (and closes) the socket for this run. */
  runId?: string;
  /** Set to false to switch the banner off for a page or a region. */
  enabled?: boolean;
}) {
  const connectionState = useWebSocketConnection();
  const toastContext = useContext(ToastContext);
  const [now, setNow] = useState(() => Date.now());
  const pausedRef = useRef(false);

  // Own the socket when the caller asks for it.
  useEffect(() => {
    if (!enabled || !runId) return;
    wsManager.connect(runId).catch(() => {
      /* the connection state carries the failure; nothing to do here */
    });
    return () => {
      wsManager.disconnect();
    };
  }, [enabled, runId]);

  // Keep the age of the last message fresh without re-rendering on every tick.
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);

  const ageMs = connectionState.lastMessageTime
    ? now - connectionState.lastMessageTime
    : null;
  const dropped =
    connectionState.hasConnected && !connectionState.isConnected;
  const pausedByAge = ageMs !== null && ageMs > STALE_BANNER_MS;
  const paused = enabled && (dropped || pausedByAge);

  // The resume toast fires once per incident: when the banner goes away
  // because the live data came back.
  useEffect(() => {
    if (paused) {
      pausedRef.current = true;
      return;
    }
    if (pausedRef.current) {
      pausedRef.current = false;
      toastContext?.addToast({
        type: 'success',
        title: RESUMED_TOAST,
        duration: 6000,
      });
    }
  }, [paused, toastContext]);

  if (!paused) return null;

  const timestamp = staleTimestamp(connectionState.lastMessageTime);
  const reconnecting = connectionState.isReconnecting;

  return (
    <div
      className={clsx(
        'fixed top-0 left-0 right-0 z-50 px-4 py-2 animate-slide-down',
        'bg-warning/10 border-b border-warning/30',
        className,
      )}
      role="status"
      aria-live="polite"
    >
      <div className="max-w-7xl mx-auto flex items-center justify-between gap-4">
        <div className="flex items-center gap-3 flex-1 min-w-0">
          <span className="w-5 h-5 flex items-center justify-center shrink-0">
            <WifiOff className="w-5 h-5 text-warning" aria-hidden="true" />
          </span>
          <span className="font-body text-body-sm text-text">
            {STALE_BANNER_TEXT.replace('{time}', timestamp)}
          </span>
          {reconnecting && (
            <span className="font-body text-body-sm text-text-muted">
              Reconnecting (attempt {connectionState.reconnectAttempts}/5)
            </span>
          )}
        </div>

        <div className="flex items-center gap-2 flex-shrink-0">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => wsManager.reconnect()}
            className="flex items-center gap-1"
          >
            <RotateCcw className="w-4 h-4" aria-hidden="true" />
            Reconnect
          </Button>
        </div>
      </div>
    </div>
  );
}

/**
 * Component that shows stale data indicator inline (for use in panels/cards)
 */
export function InlineStaleIndicator({
  lastUpdate,
  threshold = STALE_WARNING_MS,
  className = '',
}: {
  lastUpdate: number | null;
  threshold?: number;
  className?: string;
}) {
  const isStale = lastUpdate !== null && Date.now() - lastUpdate > threshold;

  if (!isStale) return null;

  const secondsAgo = Math.round((Date.now() - (lastUpdate as number)) / 1000);

  return (
    <span className={clsx('inline-flex items-center gap-1 text-caption text-warning', className)}>
      <span className="w-2 h-2 rounded-full bg-warning animate-pulse" aria-hidden="true" />
      <span>Paused ({secondsAgo}s ago)</span>
    </span>
  );
}

/**
 * Connection status indicator for headers/toolbars
 */
export function ConnectionStatusIndicator({ className = '' }: { className?: string }) {
  const connectionState = useWebSocketConnection();

  if (connectionState.isReconnecting) {
    return (
      <span className={clsx('inline-flex items-center gap-1.5 text-caption text-info', className)}>
        <span className="w-3 h-3 border-2 border-info border-t-transparent rounded-full animate-spin" aria-hidden="true" />
        <span>Reconnecting…</span>
      </span>
    );
  }

  if (!connectionState.isConnected) {
    return (
      <span className={clsx('inline-flex items-center gap-1.5 text-caption text-violation', className)}>
        <span className="w-2 h-2 rounded-full bg-violation" aria-hidden="true" />
        <span>Disconnected</span>
      </span>
    );
  }

  if (connectionState.stale) {
    return (
      <span className={clsx('inline-flex items-center gap-1.5 text-caption text-warning', className)}>
        <span className="w-2 h-2 rounded-full bg-warning animate-pulse" aria-hidden="true" />
        <span>Paused</span>
      </span>
    );
  }

  return (
    <span className={clsx('inline-flex items-center gap-1.5 text-caption text-energy', className)}>
      <span className="w-2 h-2 rounded-full bg-energy animate-pulse" aria-hidden="true" />
      <span>Live</span>
    </span>
  );
}
