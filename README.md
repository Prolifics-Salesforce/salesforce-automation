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
    scripts/             Vercel helpers (admin passwords, push .env settings)
    tests/               Pytest suites (see "What is tested")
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

**Org-specific tests:** the Lead stage-gate, Lead automation, Service
Interest and end-to-end tests follow this org's custom setup (validation
rules per Lead status, `Lead_Stage_History__c`, `Pursuit__c`, LeadTrigger,
PursuitOpportunityTrigger). On an org without them those checks skip or
need adjusting; the standard-object tests run on any org.

## What is tested

| Module | Tests | Covers |
|---|---|---|
| Authentication | 6 | Token issue, wrong secret, missing / forged token, API version, daily API limit |
| Lead | 20 | CRUD, SOQL, required fields, invalid email, unknown field, a stage gate per status, stage history and follow-up task automation |
| Account | 8 | CRUD, child contacts query, cascade delete, bulk create/delete of 25, all-or-none rollback |
| Contact | 6 | Linked to account, re-parenting, required fields, invalid email, wrong parent type |
| Opportunity | 7 | Open / Closed Won / Closed Lost, forecast category, pipeline totals by stage, required fields |
| Case | 3 | Open for a customer, close (closed date), query escalated |
| Metadata | 8 | Required fields of standard objects, stage values, custom picklists |
| End-to-end flows | 1 | Lead → qualified → Account, Contact, Opportunity → Pursuit → Closed Won |

**End-to-end use case** (`tests/integration/test_lead_to_won_deal_e2e.py`):
a web lead is captured, blocked from "Contacted" without contact details,
qualified New → Contacted → Nurturing → MQL → SQL → Opportunity (satisfying
each stage's validation rule), then the account, contact (the duplicate rule
warns it matches the lead; saved anyway, as in the UI) and opportunity are
created; Qualification opens a Pursuit and Closed Won hands it over. The run
page shows the step log.

**Test data** is named `TestHub …` and deleted after every test, including
records the org's triggers create (stage history, pursuits). Helpers:
`sf_client.query / get_record / create / update / create_many / delete_many`,
the `records` fixture (`records.create(...)` cleans up automatically), the
`tag` fixture with `unique_name()`, and `assert_sf_error(response, status,
errorCode, message, field)`.

**Known defect found:** each Lead status change runs the Lead automation
twice: duplicate `Lead_Stage_History__c` rows and duplicate follow-up tasks
(e.g. two "Complete Initial Discussion" tasks). `tests/api/lead/test_lead_automation.py`
fails until it is fixed in the org (likely LeadTrigger re-running in the same
transaction; a static "already ran" guard in the handlers fixes it).

## 2. Salesforce Orgs and Environment Variables

**Recommended: add orgs in the portal.** Open **Settings → Salesforce orgs →
Add org** (admin only), paste the My Domain URL, API version, Consumer Key and
Consumer Secret, press **Test connection**, then save. Add as many orgs as you
need (Dev, QA, UAT...); pick one per run in the Run dialog, and every run is
tagged with the org it used. Secrets are encrypted in the database
(`SETTINGS_KEY`) and are never sent back to the browser.

The `SF_*` variables below are optional: when set, they appear as a read-only
"Server environment" org, used when no org is saved in the portal. They are
also what `pytest` uses from the command line.

Copy `.env.example` to `.env` and fill it in. Never commit `.env`.

| Variable | Required | Description |
|---|---|---|
| `SF_CLIENT_ID` | CLI only | Consumer Key of the Salesforce app |
| `SF_CLIENT_SECRET` | CLI only | Consumer Secret of the Salesforce app |
| `SF_LOGIN_URL` | CLI only | Org My Domain URL (`https://<domain>.my.salesforce.com`) |
| `SF_API_VERSION` | CLI only | REST API version, e.g. `v68.0` |
| `SF_ENV` | No | Environment label (default from `config/config.yaml`) |
| `DATABASE_URL` | No locally / auto on Vercel | Postgres URL for run history |
| `TEST_RUN_TIMEOUT` | No | Seconds per dashboard run (default 270, max ~290) |
| `CORS_ORIGINS` | No | Only if dashboard and API are on different sites |
| `ADMIN_PASSWORD` | For setup in the browser | Admin sign-in: manage orgs, write tests |
| `SETTINGS_KEY` | Recommended | Encryption key for org secrets in the database |
| `PORTAL_PASSWORD` | No | Everyone must sign in to view and run tests |
| `PORTAL_SECRET` | No | Key for signing sessions (defaults to the passwords) |
| `PORTAL_WORKSPACE` | No | Folder for the test workspace (default: system temp) |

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

## 4. Portal Features

- **Dashboard** - pass rate, run success rate, average run time, results per
  run and duration charts, module health, failing/flaky tests, slowest tests
- **Test Runs** - full history with status filter and pagination; run
  detail with per-test outcome, failure message, traceback and captured
  output, console log, re-run / re-run failed, export to JUnit XML, CSV, JSON
- **Test Cases** - catalog discovered from `tests/` (pytest collection),
  grouped by module, with tags, last result, last-10 history, pass rate,
  average time and flaky detection; run one test, a selection or a module
- **Run scopes** - full suite, selected modules, selected tests, optionally
  filtered by a pytest marker (`@smoke`, `@regression`, ...). Only one run
  executes at a time
- **Settings** - several named Salesforce orgs (add, edit, test the
  connection, set a default), encrypted secrets, access, database and
  runtime status, and a step-by-step guide for creating the Salesforce app
- **Org picker** - each run targets the chosen org; history shows the org
- **Write tests in the browser** (admin) - Test cases → New test: code
  editor with line numbers, live syntax check, ready-made snippets
  (field checks, picklists, SOQL, create/delete, negative cases) and `.py`
  upload. Saved in the database and run exactly like repository tests,
  with the same `sf_client` / `metadata_service` fixtures
- **Command menu** (`Ctrl K` or `/`): jump to pages, runs and tests, start
  module runs, switch theme. Shortcuts: `R` run tests, `G` then `D`/`R`/`T`/`E`
  to change page, `←`/`→` between runs on a run page
- Instant navigation: pages are code-split, and links prefetch their page
  and data on hover; data is cached and refreshed in the background
- Light and dark themes (solid colors), motion that respects the OS
  "reduce motion" setting, keyboard accessible, bottom tab bar on phones
- Roles: optional sign-in for everyone (`PORTAL_PASSWORD`) and an admin
  role (`ADMIN_PASSWORD`) for changing orgs and tests

## 5. API

Interactive docs: `/api/docs`

| Method | Path | Description |
|---|---|---|
| GET | `/api/health` | Backend, database and Salesforce-config status (public) |
| GET | `/api/auth/session` | Whether sign-in is enabled / the caller is signed in |
| POST | `/api/auth/login`, `/api/auth/logout` | Portal sign-in (when `PORTAL_PASSWORD` is set) |
| GET | `/api/config` | Environment details (no secrets) |
| GET | `/api/tests` | Test catalog with per-test history and stats |
| POST | `/api/runs` | Start a run: `{"modules": [], "nodeids": [], "marker": null, "connection_id": "3"}` |
| GET | `/api/connections` | Saved orgs (no secrets) |
| POST, PUT, DELETE | `/api/connections[/{id}]` | Manage orgs (admin) |
| POST | `/api/connections/{id}/check` | Test a saved org's sign-in |
| POST | `/api/connections/check` | Test unsaved values (admin) |
| GET | `/api/custom-tests[/{id}]` | Tests written in the portal |
| POST, PUT, DELETE | `/api/custom-tests[/{id}]` | Manage them (admin) |
| GET | `/api/runs?limit&offset&status` | Run history |
| GET | `/api/runs/{id}` | One run with per-test results and output |
| GET | `/api/runs/{id}/junit.xml` | JUnit XML export for CI tools |
| GET | `/api/stats?window=30` | Dashboard aggregates and trend |

Runs are stored in `test_runs` and `test_results`; tables and later column
additions are created automatically on first use.

## 6. Deploy (Vercel)

One Vercel project (`salesforce-automation`, team `prolifics-si-team`)
serves both the dashboard and the API. The database is a Neon Postgres
created through the Vercel Marketplace; it sets `DATABASE_URL` and related
variables on the project automatically.

**Admin access (once)** - sets `ADMIN_PASSWORD`, optionally
`PORTAL_PASSWORD`, and a random `SETTINGS_KEY` on Vercel, then redeploys.
Passwords are typed hidden:

    powershell -ExecutionPolicy Bypass -File scripts\set-admin-password.ps1

Then sign in as admin under **Settings** and add your orgs there.

**Salesforce settings from `.env` (optional)** - copies `SF_*` to Vercel
and redeploys (values are stored as Sensitive and never printed):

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

- Org client secrets are encrypted at rest (Fernet, key from `SETTINGS_KEY`)
  and are write-only: the API never returns them.
- Login URLs must be `https://*.salesforce.com`, so the server only ever
  sends credentials to Salesforce.
- Tests written in the portal run as Python on the server, so only admins
  can create or change them; their process gets the selected org's
  credentials but not the database URL, passwords or other server secrets.

- Never commit `.env`, `.env.local`, Salesforce credentials, access tokens
  or private keys (all are in `.gitignore` and `.vercelignore`).
- Without `PORTAL_PASSWORD`, anyone with the URL can view run history and
  start a test run against the configured org. Set it (Vercel > Project >
  Settings > Environment Variables, then redeploy) before sharing the link,
  and prefer a sandbox org.
