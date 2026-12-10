# Salesforce Test Automation Framework

A modular Salesforce API test automation framework (Python + Pytest) with a
web dashboard (React) to run the suite and keep a history of every run.

**Live:** https://salesforce-automation-omega.vercel.app
(API docs: https://salesforce-automation-omega.vercel.app/api/docs)

## Technology Stack

- Python 3.12, Pytest, Requests, Allure reporting
- Salesforce REST API with OAuth 2.0 Client Credentials flow
- FastAPI backend, React (Vite) dashboard
- Postgres (Neon) for run history
- Hosted on Vercel (dashboard as static site, API as a Python function)

## Project Structure

    api/index.py         Vercel entry point for the FastAPI app
    backend/             FastAPI app, pytest runner, database access
    config/config.yaml   Non-secret defaults (timeout, log level, env name)
    framework/           Auth, Salesforce client, services, logging
    frontend/            React dashboard (see frontend/README.md)
    scripts/             Helper scripts (push .env settings to Vercel)
    tests/               Pytest suites (api/lead, api/account, ...)
    vercel.json          Build, routing and function settings

## 1. Salesforce Setup

The framework logs in with the **OAuth 2.0 Client Credentials flow**, so you
need an app in your Salesforce org (sandbox recommended):

1. Setup > **External Client App Manager** (or App Manager > New Connected App).
2. Enable OAuth, add the scope **Manage user data via APIs (api)**.
3. Turn on **Enable Client Credentials Flow** and set a **Run As** user
   (an integration user with access to the objects under test).
4. Copy the **Consumer Key** and **Consumer Secret**.
5. Note your org's **My Domain URL** (Setup > My Domain), e.g.
   `https://acme--qa.sandbox.my.salesforce.com`.

> The client credentials flow only works with the My Domain URL, not with
> `login.salesforce.com` or `test.salesforce.com`.

**Org-specific test data:** the current metadata tests expect a
multi-select picklist `Service_Interest__c` on **Lead** containing the values
AI, Data, SAP, Salesforce, QE and Cloud. Against an org without that field
those tests fail; adjust `tests/api/metadata/` for your org.

## 2. Environment Variables

Copy `.env.example` to `.env` and fill it in. Never commit `.env`.

| Variable | Required | Description |
|---|---|---|
| `SF_CLIENT_ID` | Yes | Consumer Key of the Salesforce app |
| `SF_CLIENT_SECRET` | Yes | Consumer Secret of the Salesforce app |
| `SF_LOGIN_URL` | Yes | Org My Domain URL (`https://<domain>.my.salesforce.com`) |
| `SF_API_VERSION` | Yes | REST API version, e.g. `v68.0` |
| `SF_ENV` | No | Environment label (default from `config/config.yaml`) |
| `DATABASE_URL` | No locally / auto on Vercel | Postgres URL for run history |
| `TEST_RUN_TIMEOUT` | No | Seconds per dashboard run (default 270, max ~290) |
| `CORS_ORIGINS` | No | Only if dashboard and API are on different sites |

`SF_USERNAME` and `SF_PRIVATE_KEY_PATH` are not used by the current login
method. The dashboard has its own optional `frontend/.env` (see
`frontend/.env.example`); normally it needs nothing.

## 3. Run Locally

Create a virtual environment and install dependencies:

    python -m venv .venv
    .venv\Scripts\activate
    pip install -r requirements.txt

Check the Salesforce connection:

    python -m framework.authentication.salesforce_auth

### Tests from the command line

    python -m pytest tests                  # everything (what the dashboard runs)
    python -m pytest tests/api/lead         # one module
    python -m pytest tests -m smoke         # by marker (see pytest.ini)
    python -m pytest tests --junitxml=reports/results.xml

### Dashboard + API

Terminal 1 (project root, venv active):

    uvicorn backend.main:app --port 8000

Terminal 2:

    cd frontend
    npm install
    npm run dev

Open http://localhost:5173. Vite forwards `/api` to port 8000.
Without `DATABASE_URL` everything works except Execution History. To use the
hosted database locally, add its URL to `.env`
(`vercel env pull .env.local` downloads it, then copy `DATABASE_URL`).

## 4. API

| Method | Path | Description |
|---|---|---|
| GET | `/api/health` | Backend, database and Salesforce-config status |
| POST | `/api/tests/run-all` | Run the whole pytest suite and save the result |
| GET | `/api/runs?limit=20` | Recent runs (from the database) |
| GET | `/api/runs/{id}` | One run with per-test results and output |

Runs are stored in two tables, created automatically on first use:
`test_runs` (one row per run) and `test_results` (one row per test).

## 5. Deploy (Vercel)

One Vercel project (`salesforce-automation`, team `prolifics-si-team`)
serves both the dashboard and the API. The database is a Neon Postgres
created through the Vercel Marketplace; it sets `DATABASE_URL` and related
variables on the project automatically.

**Salesforce settings** - after filling in `.env`, copy them to Vercel and
redeploy (values are stored as Sensitive and never printed):

    powershell -ExecutionPolicy Bypass -File scripts\push-env-to-vercel.ps1

Run it again whenever the credentials change.

**Code changes** - from the project root:

    vercel deploy --prod --yes --project salesforce-automation --scope prolifics-si-team

Vercel is not connected to GitHub, so pushing to GitHub does not deploy;
run the command above after pushing.

**Limits:** a dashboard run must finish within the 300-second Vercel
function limit (`vercel.json`). For longer suites, run pytest from the
command line or CI.

## Security

- Never commit `.env`, `.env.local`, Salesforce credentials, access tokens
  or private keys (all are in `.gitignore` and `.vercelignore`).
- The live dashboard has no login: anyone with the URL can view run history
  and start a test run against the configured org. Use a sandbox org, and
  enable Vercel Deployment Protection or add authentication before pointing
  it at production data.
