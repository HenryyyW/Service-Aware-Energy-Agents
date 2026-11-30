import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { StrategyComparisonPage } from './StrategyComparisonPage';
import { api } from '../api/client';
import type { ScenarioConfig } from '../api/types';

vi.mock('../api/client', () => ({
  api: {
    getScenario: vi.fn(),
    startStrategyComparison: vi.fn(),
    getSimulationRun: vi.fn(),
    getTrajectories: vi.fn().mockResolvedValue([]),
  },
  wsManager: {
    connect: vi.fn().mockResolvedValue(undefined),
    disconnect: vi.fn(),
    reconnect: vi.fn(),
    onConnectionStateChange: vi.fn(() => () => {}),
    getConnectionState: vi.fn(() => ({
      isConnected: false,
      isReconnecting: false,
      lastMessageTime: null,
      stale: false,
      reconnectAttempts: 0,
      hasConnected: false,
    })),
  },
  STALE_BANNER_MS: 120_000,
  STALE_WARNING_MS: 60_000,
}));

const mockApi = vi.mocked(api);

const config = {
  scenario_id: 'scenario_a',
  name: 'Scenario A',
  timestep_minutes: 15,
  community_import_limit_kw: 500,
  community_export_limit_kw: 300,
} as unknown as ScenarioConfig;

const renderPage = () =>
  render(
    <MemoryRouter initialEntries={['/comparison/strategy/scenario_a']}>
      <Routes>
        <Route path="/comparison/strategy/:scenarioId" element={<StrategyComparisonPage />} />
      </Routes>
    </MemoryRouter>,
  );

beforeEach(() => {
  vi.clearAllMocks();
});

describe('StrategyComparisonPage states', () => {
  it('shows the canonical error copy with a retry, never the raw API message', async () => {
    mockApi.getScenario.mockRejectedValue(new Error('Request failed with status code 503'));
    mockApi.startStrategyComparison.mockRejectedValue(new Error('Request failed with status code 503'));

    renderPage();

    await waitFor(() => {
      expect(
        screen.getAllByText('Could not load this scenario. The scenario service is unreachable.')
          .length,
      ).toBeGreaterThan(0);
    });
    expect(screen.getByRole('button', { name: /Retry/ })).toBeInTheDocument();
    expect(screen.queryByText(/status code 503/)).toBeNull();
    expect(screen.queryByText(/Unknown/)).toBeNull();
  });

  it('retries the request when the operator asks for it', async () => {
    mockApi.getScenario.mockRejectedValueOnce(new Error('boom')).mockResolvedValue(config);
    mockApi.startStrategyComparison.mockResolvedValue({
      scenario_id: 'scenario_a',
      random_seed: 42,
      strategy_data: {},
      runs: {},
    });

    renderPage();

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Retry/ })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole('button', { name: /Retry/ }));

    await waitFor(() => {
      expect(mockApi.getScenario).toHaveBeenCalledTimes(2);
    });
  });

  it('shows the canonical empty state with a way to run the strategies', async () => {
    mockApi.getScenario.mockResolvedValue(config);
    mockApi.startStrategyComparison.mockResolvedValue({
      scenario_id: 'scenario_a',
      random_seed: 42,
      strategy_data: {},
      runs: {},
    });

    renderPage();

    await waitFor(() => {
      expect(
        screen.getByText('No runs yet for this scenario. Run the four strategies to compare them.'),
      ).toBeInTheDocument();
    });
    const button = screen.getByRole('button', { name: 'Run strategies' });
    fireEvent.click(button);
    await waitFor(() => {
      expect(mockApi.startStrategyComparison).toHaveBeenCalledTimes(2);
    });
  });

  it('keeps a failed strategy in the matrix instead of hiding the row', async () => {
    mockApi.getScenario.mockResolvedValue(config);
    mockApi.startStrategyComparison.mockResolvedValue({
      scenario_id: 'scenario_a',
      random_seed: 42,
      strategy_data: {},
      runs: { rule_based: 'run_rule', mpc: 'run_mpc' },
    });
    mockApi.getSimulationRun.mockImplementation(async (runId: string) => ({
      run_id: runId,
      scenario_id: 'scenario_a',
      controller_type: runId === 'run_rule' ? 'rule_based' : 'mpc',
      status: runId === 'run_rule' ? 'completed' : 'failed',
      random_seed: 42,
      energy_metrics: { total_cost: 100, carbon_emissions_kg: 10 },
      grid_metrics: { voltage_violations_count: 0, max_voltage_pu: 1.0 },
    }));

    renderPage();

    await waitFor(() => {
      expect(screen.getByLabelText('Strategy comparison matrix')).toBeInTheDocument();
    });
    await waitFor(() => {
      expect(screen.getByText('Run failed')).toBeInTheDocument();
    });
    expect(screen.getAllByText('Rule-based').length).toBeGreaterThan(0);
    expect(screen.getAllByText('MPC').length).toBeGreaterThan(0);
  });
});
