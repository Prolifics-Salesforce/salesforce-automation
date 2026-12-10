
import { useEffect, useState } from 'react'
import './App.css'
import { checkBackendHealth, runAllTests } from './services/api'

function App() {

  const [backendStatus, setBackendStatus] = useState('Checking...')
  const [isRunning, setIsRunning] = useState(false)
  const [executionResult, setExecutionResult] = useState(null)
  const [executionError, setExecutionError] = useState('')

  const [stats, setStats] = useState({
    total: 0,
    passed: 0,
    failed: 0,
    skipped: 0
  })

  useEffect(() => {

    async function checkConnection() {
      const result = await checkBackendHealth()

      setBackendStatus(
        result ? 'Connected' : 'Disconnected'
      )
    }

    checkConnection()

  }, [])

  
function extractTestCounts(output) {

  const passed = Number(
    output.match(/(\d+)\s+passed/)?.[1] || 0
  )

  const failed = Number(
    output.match(/(\d+)\s+failed/)?.[1] || 0
  )

  const skipped = Number(
    output.match(/(\d+)\s+skipped/)?.[1] || 0
  )

  const total = passed + failed + skipped

  console.log("Pytest output:", output)

  console.log("Extracted test counts:", {
    total,
    passed,
    failed,
    skipped
  })

  return {
    total,
    passed,
    failed,
    skipped
  }
}


  async function handleRunAllTests() {

    setIsRunning(true)
    setExecutionError('')
    setExecutionResult(null)

    setStats({
      total: 0,
      passed: 0,
      failed: 0,
      skipped: 0
    })

    try {

      const result = await runAllTests()

      setExecutionResult(result)

      const counts = extractTestCounts(result.output || '')

      setStats(counts)

    } catch (error) {

      setExecutionError(
        'Unable to execute tests. Please check the backend connection.'
      )

    } finally {

      setIsRunning(false)

    }
  }

  return (
    <div className="dashboard">

      <aside className="sidebar">

        <h2>SF <span>TestHub</span></h2>

        <p className="menu-label">MAIN MENU</p>

        <nav>
          <a className="active">Dashboard</a>
          <a>Test Suites</a>
          <a>Test Execution</a>
          <a>Execution History</a>
          <a>Reports</a>
        </nav>

        <div className="sidebar-bottom">
          <p>Salesforce Automation</p>
          <span>Framework v1.0</span>
        </div>

      </aside>

      <main className="main-content">

        <header className="topbar">

          <div>
            <h1>Dashboard</h1>
            <p>Monitor and execute your Salesforce tests</p>
          </div>

          <div className="environment">
            <span className={`status-dot ${
              backendStatus === 'Connected' ? '' : 'offline'
            }`}></span>

            Backend: {backendStatus}
          </div>

        </header>

        <section className="welcome">

          <div>
            <h2>Welcome to TestHub</h2>
            <p>Manage and monitor your Salesforce automation suite.</p>
          </div>

          <button
            className="run-button"
            onClick={handleRunAllTests}
            disabled={isRunning || backendStatus !== 'Connected'}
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
            <h2 className="danger">{stats.failed}</h2>
            <span>Tests requiring attention</span>
          </div>

          <div className="stat-card">
            <p>Skipped</p>
            <h2>{stats.skipped}</h2>
            <span>Tests not executed</span>
          </div>

        </section>

        <section className="content-grid">

          <div className="panel">

            <h3>Test Execution</h3>

            <p className="muted">
              {isRunning
                ? 'Pytest execution is in progress...'
                : executionResult
                  ? `Execution status: ${executionResult.status}`
                  : 'Your test execution summary will appear here.'}
            </p>

            {isRunning && (
              <div className="empty-state">
                Executing Salesforce tests. Please wait...
              </div>
            )}

            {!isRunning && !executionResult && !executionError && (
              <div className="empty-state">
                No test execution data available.
              </div>
            )}

            {executionError && (
              <div className="empty-state">
                {executionError}
              </div>
            )}

            {executionResult && (
              <div className="execution-summary">

                <p>
                  Exit Code: {executionResult.return_code}
                </p>

                <p>
                  Result: {executionResult.status.toUpperCase()}
                </p>

                {executionResult.status === 'no_tests' && (
                  <p>No tests were discovered by Pytest.</p>
                )}

                <pre className="test-output">
                  {executionResult.output}
                  {executionResult.errors}
                </pre>

              </div>
            )}

          </div>

          <div className="panel">

            <h3>Test Modules</h3>

            {[
              'Lead Management',
              'Account Management',
              'Contact Management',
              'Opportunity Management',
              'Metadata Validation'
            ].map(module => (

              <div className="module-row" key={module}>
                <span>{module}</span>
                <span>View execution results</span>
              </div>

            ))}

          </div>

        </section>

      </main>

    </div>
  )
}

export default App
