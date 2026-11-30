import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, act } from '@testing-library/react';
import { StaleDataBanner } from './StaleDataBanner';
import { ToastProvider } from './Toast';
import { useWebSocketConnection } from '../../hooks/useWebSocket';
import { wsManager } from '../../api/client';

vi.mock('../../hooks/useWebSocket', () => ({
  useWebSocketConnection: vi.fn(),
}));

vi.mock('../../api/client', () => ({
  wsManager: {
    connect: vi.fn().mockResolvedValue(undefined),
    disconnect: vi.fn(),
    reconnect: vi.fn(),
  },
  STALE_BANNER_MS: 120_000,
  STALE_WARNING_MS: 60_000,
}));

const mockedConnection = vi.mocked(useWebSocketConnection);
const mockedWsManager = vi.mocked(wsManager);

function connectionState(overrides: Partial<ReturnType<typeof useWebSocketConnection>> = {}) {
  return {
    isConnected: true,
    isReconnecting: false,
    lastMessageTime: Date.now(),
    stale: false,
    reconnectAttempts: 0,
    hasConnected: true,
    ...overrides,
  };
}

/**
 * Stage 1 content spec §1.2 — the live-data banner.
 */
describe('StaleDataBanner', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-11-29T14:02:00Z'));
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('stays quiet while the data is younger than 60 s', () => {
    mockedConnection.mockReturnValue(connectionState({ lastMessageTime: Date.now() - 30_000 }));
    render(<StaleDataBanner />);
    expect(screen.queryByText(/Live data paused/)).toBeNull();
  });

  it('stays quiet between 60 s and 120 s', () => {
    mockedConnection.mockReturnValue(connectionState({ lastMessageTime: Date.now() - 61_000 }));
    render(<StaleDataBanner />);
    expect(screen.queryByText(/Live data paused/)).toBeNull();
  });

  it('shows the canonical sentence with the absolute and relative time after 120 s', () => {
    mockedConnection.mockReturnValue(connectionState({ lastMessageTime: Date.now() - 121_000 }));
    render(<StaleDataBanner />);
    const banner = screen.getByText(/Live data paused — showing values as of/);
    expect(banner).toBeInTheDocument();
    // {time} = absolute time + relative time
    expect(banner.textContent).toMatch(/\d{2}:\d{2} \(.*ago\)/);
  });

  it('appears as soon as the socket dropped', () => {
    mockedConnection.mockReturnValue(
      connectionState({ isConnected: false, hasConnected: true, lastMessageTime: Date.now() }),
    );
    render(<StaleDataBanner />);
    expect(screen.getByText(/Live data paused — showing values as of/)).toBeInTheDocument();
  });

  it('does not claim stale data when the socket never opened', () => {
    mockedConnection.mockReturnValue(
      connectionState({ isConnected: false, hasConnected: false, lastMessageTime: null }),
    );
    render(<StaleDataBanner />);
    expect(screen.queryByText(/Live data paused/)).toBeNull();
  });

  it('reconnects in place instead of reloading the page', () => {
    mockedConnection.mockReturnValue(
      connectionState({ isConnected: false, hasConnected: true, lastMessageTime: null }),
    );
    render(<StaleDataBanner />);
    fireEvent.click(screen.getByRole('button', { name: /Reconnect/ }));
    expect(mockedWsManager.reconnect).toHaveBeenCalledTimes(1);
  });

  it('announces that the live data resumed', () => {
    mockedConnection.mockReturnValue(
      connectionState({ isConnected: false, hasConnected: true, lastMessageTime: Date.now() - 130_000 }),
    );
    const { rerender } = render(
      <ToastProvider>
        <StaleDataBanner />
      </ToastProvider>,
    );
    expect(screen.getByText(/Live data paused/)).toBeInTheDocument();

    mockedConnection.mockReturnValue(connectionState({ lastMessageTime: Date.now() }));
    act(() => {
      rerender(
        <ToastProvider>
          <StaleDataBanner />
        </ToastProvider>,
      );
    });

    expect(screen.getByText('Live data resumed.')).toBeInTheDocument();
    expect(screen.queryByText(/Live data paused/)).toBeNull();
  });
});
