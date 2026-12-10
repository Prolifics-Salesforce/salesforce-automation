import { useCallback, useEffect, useState } from 'react'
import './App.css'
import {
  checkBackendHealth,
  getRun,
  listRuns,
  runAllTests,
} from './services/api'

const MODULES = [
  { key: 'lead', label: 'Lead Management' },
  { key: 'account', label: 'Account Management' },
  { key: 'contact', label: 'Contact Management' },
  { key: 'opportunity', label: 'Opportunity Management' },
  { key: 'metadata', label: 'Metadata Validation' },
]

const EMPTY_STATS = { total: 0, passed: 0, failed: 0, skipped: 0, errors: 0 }

function formatDate(iso) {
  if (!iso) return '—'
  return new Date(iso).toLocaleString()
}

function formatDuration(ms) {
  if (ms == null) return '—'
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`
}

function summaryOf(run) {
  if (!run) return EMPTY_STATS
  if (run.summary) return run.summary
  return {
    total: run.total ?? 0,
    passed: run.passed ?? 0,
    failed: run.failed ?? 0,
    skipped: run.skipped ?? 0,
    errors: run.errors_count ?? 0,
  }
}

function App() {

  const [health, setHealth] = useState(null)
  const [healthChecked, setHealthChecked] = useState(false)

  const [isRunning, setIsRunning] = useState(false)
  const [currentRun, setCurrentRun] = useState(null)
  const [executionError, setExecutionError] = useState('')

  const [history, setHistory] = useState([])
  const [historyError, setHistoryError] = useState('')
  const [showOutput, setShowOutput] = useState(false)

  const backendConnected = Boolean(health)
  const databaseConnected = health?.database === 'connected'

  const loadHistory = useCallback(async () => {
    try {
      const data = await listRuns(20)
      setHistory(data.runs || [])
      setHistoryError('')
      return data.runs || []
    } catch (error) {
      setHistoryError(`Unable to load history: ${error.message}`)
      return []
    }
  }, [])

  useEffect(() => {

    async function init() {
      const result = await checkBackendHealth()
      setHealth(result)
      setHealthChecked(true)

      if (result?.database === 'connected') {
        const runs = await loadHistory()
        if (runs.length) {
          try {
            setCurrentRun(await getRun(runs[0].id))
          } catch {
            // the latest run simply won't be preselected
          }
        }
      }
    }

    init()

  }, [loadHistory])

  async function handleRunAllTests() {

    setIsRunning(true)
    setExecutionError('')
    setShowOutput(false)

    try {
      const result = await runAllTests()
      setCurrentRun(result)
      if (databaseConnected) await loadHistory()
    } catch (error) {
      setExecutionError(
        `Unable to execute tests: ${error.message}`
      )
    } finally {
      setIsRunning(false)
    }
  }

  async function handleSelectRun(id) {
    try {
      setShowOutput(false)
      setCurrentRun(await getRun(id))
    } catch (error) {
      setExecutionError(`Unable to load run #${id}: ${error.message}`)
    }
  }

  const stats = summaryOf(currentRun)
  const tests = currentRun?.tests || []

  function moduleStatus(key) {
    const moduleTests = tests.filter(t => t.module === key)
    if (!currentRun) return { text: 'Not run yet', cls: '' }
    if (!moduleTests.length) return { text: 'No tests yet', cls: '' }
    const failed = moduleTests.filter(
      t => t.outcome === 'failed' || t.outcome === 'error'
    ).length
    const passed = moduleTests.filter(t => t.outcome === 'passed').length
    return failed
      ? { text: `${failed} failed / ${moduleTests.length}`, cls: 'failed' }
      : { text: `${passed}/${moduleTests.length} passed`, cls: 'passed' }
  }

  const backendLabel = !healthChecked
    ? 'Checking...'
    : backendConnected ? 'Connected' : 'Disconnected'

  const databaseLabel = !healthChecked
    ? 'Checking...'
    : !health ? 'Unknown'
    : health.database === 'connected' ? 'Connected'
    : health.database === 'not_configured' ? 'Not configured'
    : 'Error'

  return (
    <div className="dashboard">

      <aside className="sidebar">

        <h2>SF <span>TestHub</span></h2>

        <p className="menu-label">MAIN MENU</p>

        <nav>
          <a className="active" href="#dashboard">Dashboard</a>
          <a href="#execution">Test Execution</a>
          <a href="#history">Execution History</a>
        </nav>

        <div className="sidebar-bottom">
          <p>Salesforce Automation</p>
          <span>Framework v1.1</span>
        </div>

      </aside>

      <main className="main-content" id="dashboard">

        <header className="topbar">

          <div>
            <h1>Dashboard</h1>
            <p>Monitor and execute your Salesforce tests</p>
          </div>

          <div className="status-pills">
            <div className="environment">
              <span className={`status-dot ${backendConnected ? '' : 'offline'}`}></span>
              Backend: {backendLabel}
            </div>
            <div className="environment">
              <span className={`status-dot ${databaseConnected ? '' : 'offline'}`}></span>
              Database: {databaseLabel}
            </div>
          </div>

        </header>

        {health && !health.salesforce_configured && (
          <div className="notice" style={{ marginBottom: 20 }}>
            Salesforce credentials are not configured on the server
            (SF_CLIENT_ID / SF_CLIENT_SECRET). Test runs will fail until they are set.
          </div>
        )}

        <section className="welcome">

          <div>
            <h2>Welcome to TestHub</h2>
            <p>Manage and monitor your Salesforce automation suite.</p>
          </div>

          <button
            className="run-button"
            onClick={handleRunAllTests}
            disabled={isRunning || !backendConnected}
          >
            {isRunning ? 'Running Tests...' : '▶ Run All Tests'}
          </button>

        </section>

        <section className="stats">

          <div className="stat-card">
            <p>Total Tests</p>
            <h2>{stats.total}</h2>
            <span>Test cases executed</span>
          </div>

          <div className="stat-card">
            <p>Passed</p>
            <h2 className="success">{stats.passed}</h2>
            <span>Successful tests</span>
          </div>

          <div className="stat-card">
            <p>Failed</p>
            <h2 className="danger">{stats.failed + (stats.errors || 0)}</h2>
            <span>Tests requiring attention</span>
          </div>

          <div className="stat-card">
            <p>Skipped</p>
            <h2>{stats.skipped}</h2>
            <span>Tests not executed</span>
          </div>

        </section>

        <section className="content-grid" id="execution">

          <div className="panel">

            <h3>
              Test Execution
              {currentRun?.id ? ` — Run #${currentRun.id}` : ''}
            </h3>

            <p className="muted">
              {isRunning
                ? 'Pytest execution is in progress...'
                : currentRun
                  ? `${formatDate(currentRun.started_at)} · ${formatDuration(currentRun.duration_ms)}`
                  : 'Your test execution summary will appear here.'}
            </p>

            {isRunning && (
              <div className="empty-state">
                Executing Salesforce tests. Please wait...
              </div>
            )}

            {!isRunning && !currentRun && !executionError && (
              <div className="empty-state">
                No test execution data available.
              </div>
            )}

            {executionError && (
              <div className="notice">{executionError}</div>
            )}

            {!isRunning && currentRun && (
              <div className="execution-summary">

                <p>
                  Result: <span className={`badge ${currentRun.status}`}>
                    {currentRun.status}
                  </span>
                  {' '}· Exit code {currentRun.return_code}
                </p>

                {currentRun.status === 'no_tests' && (
                  <p>No tests were discovered by Pytest.</p>
                )}

                {currentRun.db_error && (
                  <div className="notice">
                    Run finished but was not saved to the database: {currentRun.db_error}
                  </div>
                )}

                {tests.length > 0 && (
                  <div className="test-list">
                    {tests.map(t => (
                      <div key={t.nodeid}>
                        <div className="test-row">
                          <span className="test-name">{t.module} › {t.name}</span>
                          <span className="test-meta">
                            {t.duration_s != null && `${t.duration_s.toFixed(2)}s`}
                            <span className={`badge ${t.outcome}`}>{t.outcome}</span>
                          </span>
                        </div>
                        {t.message && t.outcome !== 'passed' && (
                          <div className="test-message">{t.message}</div>
                        )}
                      </div>
                    ))}
                  </div>
                )}

                {(currentRun.output || currentRun.errors) && (
                  <>
                    <button
                      className="link-button"
                      style={{ marginTop: 12 }}
                      onClick={() => setShowOutput(v => !v)}
                    >
                      {showOutput ? 'Hide' : 'Show'} full pytest output
                    </button>
                    {showOutput && (
                      <pre className="test-output">
                        {currentRun.output}
                        {currentRun.errors}
                      </pre>
                    )}
                  </>
                )}

              </div>
            )}

          </div>

          <div className="panel">

            <h3>Test Modules</h3>

            {MODULES.map(module => {
              const status = moduleStatus(module.key)
              return (
                <div className="module-row" key={module.key}>
                  <span>{module.label}</span>
                  {status.cls
                    ? <span className={`badge ${status.cls}`}>{status.text}</span>
                    : <span>{status.text}</span>}
                </div>
              )
            })}

          </div>

        </section>

        <section className="panel history-panel" id="history">

          <h3>Execution History</h3>

          {!databaseConnected && healthChecked && (
            <p className="muted">
              History is stored in the database, which is {databaseLabel.toLowerCase()}.
            </p>
          )}

          {historyError && <div className="notice">{historyError}</div>}

          {databaseConnected && !history.length && !historyError && (
            <div className="empty-state">No runs recorded yet.</div>
          )}

          {history.length > 0 && (
            <table className="history-table">
              <thead>
                <tr>
                  <th>Run</th>
                  <th>Started</th>
                  <th>Status</th>
                  <th>Passed</th>
                  <th>Failed</th>
                  <th>Skipped</th>
                  <th>Duration</th>
                </tr>
              </thead>
              <tbody>
                {history.map(run => (
                  <tr
                    key={run.id}
                    className={`clickable ${currentRun?.id === run.id ? 'selected' : ''}`}
                    onClick={() => handleSelectRun(run.id)}
                  >
                    <td>#{run.id}</td>
                    <td>{formatDate(run.started_at)}</td>
                    <td><span className={`badge ${run.status}`}>{run.status}</span></td>
                    <td className="success">{run.passed}</td>
                    <td className="danger">{run.failed + run.errors_count}</td>
                    <td>{run.skipped}</td>
                    <td>{formatDuration(run.duration_ms)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}

        </section>

      </main>

    </div>
  )
}

export default App
