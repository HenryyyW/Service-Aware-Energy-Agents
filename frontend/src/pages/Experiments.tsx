import { Search, Play, Pause, StopCircle, RefreshCw, Eye, Settings } from '../utils/lucide'
import { useMemo, useState } from 'react'
import { PreviewDataBanner } from '../components/ui/AsyncStates'
import { NO_RECORD, formatCost } from '../utils/format'
import './Experiments.css'

interface Experiment {
  id: string
  runId: string
  scenario: string
  controller: string
  regime: string
  seed: number
  status: string
  /** `undefined` when the record does not carry a cost — never 0. */
  cost?: number
  progress?: number
  startedAt: string
  duration?: string
}

/**
 * Experiments (preview view).
 *
 * The rows below are SAMPLE RECORDS used for layout review only; they are
 * never presented as live records. The page shows the canonical preview
 * banner whenever (and only whenever) those samples are on screen
 * (Stage 1 content spec §1.2). In a production build there are no samples,
 * so the page shows its empty state instead.
 */
const mockExperiments: Experiment[] = import.meta.env.DEV ? [
  { id: '1', runId: 'scenario_a_rule_based_42', scenario: 'Scenario A', controller: 'rule_based', regime: 'pool_tou', seed: 42, status: 'completed', cost: 1245.50, progress: 100, startedAt: '2026-10-30T10:00:00', duration: '45 min' },
  { id: '2', runId: 'scenario_a_mpc_42', scenario: 'Scenario A', controller: 'mpc', regime: 'pool_tou', seed: 42, status: 'completed', cost: 1180.30, progress: 100, startedAt: '2026-10-30T11:00:00', duration: '52 min' },
  { id: '3', runId: 'scenario_a_llm_agent_42', scenario: 'Scenario A', controller: 'llm_agent', regime: 'pool_tou', seed: 42, status: 'running', cost: undefined, progress: 45, startedAt: '2026-10-30T12:00:00' },
  { id: '4', runId: 'scenario_b_rule_based_42', scenario: 'Scenario B', controller: 'rule_based', regime: 'lmp', seed: 42, status: 'completed', cost: 2150.75, progress: 100, startedAt: '2026-10-29T10:00:00', duration: '38 min' },
  { id: '5', runId: 'scenario_e_multi_agent_42', scenario: 'Scenario E', controller: 'multi_agent', regime: 'p2p', seed: 42, status: 'completed', cost: 980.20, progress: 100, startedAt: '2026-10-28T15:00:00', duration: '67 min' },
] : []

const getStatusBadge = (status: string) => {
  switch (status) {
    case 'completed': return 'badge-energy'
    case 'running': return 'badge-sun'
    case 'pending': return 'badge-grid'
    case 'failed': return 'badge-violation'
    default: return 'badge-grid'
  }
}

const getStatusIcon = (status: string) => {
  switch (status) {
    case 'completed': return '✓'
    case 'running': return '⟳'
    case 'pending': return '○'
    case 'failed': return '✕'
    default: return '○'
  }
}

export default function Experiments() {
  const [searchTerm, setSearchTerm] = useState('')
  const [statusFilter, setStatusFilter] = useState('all')
  const [controllerFilter, setControllerFilter] = useState('all')
  const [scenarioFilter, setScenarioFilter] = useState('all')
  const [regimeFilter, setRegimeFilter] = useState('all')

  // The filter options are derived from the records that are on screen, so
  // they can never offer a value that does not exist in the data.
  const controllers = useMemo(
    () => [...new Set(mockExperiments.map((exp) => exp.controller))],
    [],
  )
  const scenarios = useMemo(
    () => [...new Set(mockExperiments.map((exp) => exp.scenario))],
    [],
  )
  const regimes = useMemo(
    () => [...new Set(mockExperiments.map((exp) => exp.regime))],
    [],
  )

  const filteredExperiments = mockExperiments.filter(exp => {
    const matchesSearch = exp.runId.toLowerCase().includes(searchTerm.toLowerCase())
    const matchesStatus = statusFilter === 'all' || exp.status === statusFilter
    const matchesController = controllerFilter === 'all' || exp.controller === controllerFilter
    const matchesScenario = scenarioFilter === 'all' || exp.scenario === scenarioFilter
    const matchesRegime = regimeFilter === 'all' || exp.regime === regimeFilter
    return matchesSearch && matchesStatus && matchesController && matchesScenario && matchesRegime
  })

  const isPreview = mockExperiments.length > 0;
  return (
    <div className="page">
      <div className="page-header">
        <div className="header-left">
          <h1>Experiments</h1>
          <p>Manage and monitor simulation experiments</p>
        </div>
      </div>

      {isPreview && (
        <PreviewDataBanner className="mt-3">
          Use the Run Center and Strategy Comparison pages for live records.
        </PreviewDataBanner>
      )}
      {!isPreview && (
        <div className="p-3 bg-surface/30 border border-border/30 rounded-lg mt-3" role="note">
          <p className="text-caption text-text-muted">
            No experiment records are wired to this view yet. Run a scenario and
            its runs appear on the Run Center page.
          </p>
        </div>
      )}
      <div className="card">
        <div className="card-header">
          <div className="search-filter">
            <div className="search-box">
              <Search size={18} />
              <input
                type="text"
                placeholder="Search experiments..."
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
              />
            </div>
            <div className="filters">
              <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} className="filter-select" aria-label="Status filter">
                <option value="all">All Status</option>
                <option value="completed">Completed</option>
                <option value="running">Running</option>
                <option value="pending">Pending</option>
                <option value="failed">Failed</option>
              </select>
              <select value={controllerFilter} onChange={(e) => setControllerFilter(e.target.value)} className="filter-select" aria-label="Controller filter">
                <option value="all">All Controllers</option>
                {controllers.map(c => <option key={c} value={c}>{c}</option>)}
              </select>
              <select value={scenarioFilter} onChange={(e) => setScenarioFilter(e.target.value)} className="filter-select" aria-label="Scenario filter">
                <option value="all">All Scenarios</option>
                {scenarios.map(s => <option key={s} value={s}>{s}</option>)}
              </select>
              <select value={regimeFilter} onChange={(e) => setRegimeFilter(e.target.value)} className="filter-select" aria-label="Regime filter">
                <option value="all">All Regimes</option>
                {regimes.map(r => <option key={r} value={r}>{r}</option>)}
              </select>
            </div>
          </div>
        </div>
        <div className="card-body">
          <div className="table-responsive">
            <table className="table">
              <thead>
                <tr>
                  <th>Run ID</th>
                  <th>Scenario</th>
                  <th>Controller</th>
                  <th>Regime</th>
                  <th>Seed</th>
                  <th>Status</th>
                  <th>Progress</th>
                  <th>Cost</th>
                  <th>Started</th>
                  <th>Duration</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {filteredExperiments.map((exp) => (
                  <tr key={exp.id}>
                    <td><code>{exp.runId}</code></td>
                    <td>{exp.scenario}</td>
                    <td>{exp.controller}</td>
                    <td>{exp.regime}</td>
                    <td>{exp.seed}</td>
                    <td>
                      <span className={`badge ${getStatusBadge(exp.status)}`}>
                        <span aria-hidden="true">{getStatusIcon(exp.status)}</span> {exp.status}
                      </span>
                    </td>
                    <td>
                      {exp.progress === undefined ? (
                        <span className="text-text-muted">{NO_RECORD}</span>
                      ) : (
                        <>
                          <div className="progress-bar">
                            <div className="progress-fill" style={{ width: `${exp.progress}%` }}></div>
                          </div>
                          <span className="text-sm">{exp.progress}%</span>
                        </>
                      )}
                    </td>
                    <td>{formatCost(exp.cost)}</td>
                    <td>{exp.startedAt}</td>
                    <td>{exp.duration || NO_RECORD}</td>
                    <td>
                      <div className="action-buttons">
                        <button className="btn-icon" title="View Details"><Eye size={16} /></button>
                        <button className="btn-icon" title="View Results"><Settings size={16} /></button>
                        {exp.status === 'running' && (
                          <>
                            <button className="btn-icon" title="Pause"><Pause size={16} /></button>
                            <button className="btn-icon danger" title="Stop"><StopCircle size={16} /></button>
                          </>
                        )}
                        {exp.status === 'pending' && (
                          <button className="btn-icon" title="Start"><Play size={16} /></button>
                        )}
                        <button className="btn-icon" title="Retry"><RefreshCw size={16} /></button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  )
}
