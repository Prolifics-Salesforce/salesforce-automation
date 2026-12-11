# Salesforce Test Automation Framework

A modular Salesforce API test automation framework (Python + Pytest) with a
web dashboard (React) to run the suite and keep a history of every run. It
also runs each org's own **Apex tests** and tracks their results and code
coverage, and a second suite for **ServiceNow** (see "ServiceNow testing");
the switch next to the logo chooses which platform the pages show.

**Live:** https://salesforce-automation-omega.vercel.app
(API docs: https://salesforce-automation-omega.vercel.app/api/docs)

## Technology Stack

- Python 3.12, Pytest, Requests
- Salesforce REST and Tooling APIs with OAuth 2.0 Client Credentials flow
- FastAPI backend, React (Vite) dashboard
- Postgres (Neon) for run history
- Hosted on Vercel (dashboard as static site, API as a Python function)

## Project Structure

    api/index.py         Vercel entry point for the FastAPI app
    backend/             FastAPI app, pytest runner, database access
    config/config.yaml   Non-secret defaults (timeout, log level, env name)
    framework/           Auth, Salesforce client, services, logging
    frontend/            React dashboard (see frontend/README.md)
    scripts/             Vercel helpers (push .env settings to Vercel)
    tests/               Salesforce test suites (see "What is tested")
    servicenow/          ServiceNow suite: API, native ATF and browser tests
    portal_tests/        Unit tests for the portal itself (no Salesforce)
    .github/workflows/   CI: build, lint and unit tests on every push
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

**Works on any org:** the Lead lifecycle and end-to-end tests read the
org's own lead process (its statuses, default and converted status, and the
fields the test user can see), so they run on any org. Checks for one org's
custom setup (stage-gate validation rules, `Lead_Stage_History__c`,
`Pursuit__c`, LeadTrigger, PursuitOpportunityTrigger, the Service Interest
field) run where that setup exists and skip, with the reason, elsewhere.

## What is tested

| Module | Tests | Covers |
|---|---|---|
| Apex | 15 | The test user may run Apex; test classes and methods are listed (`@TestSetup` excluded); running a class reports every method; results match Salesforce's own run record; coverage per class and trigger; org-wide coverage; running chosen methods only; abort; unknown, malformed and empty choices refused; a failing test shows its message and line (temporary class, Developer Edition orgs and sandboxes only, deleted afterwards) |
| Authentication | 6 | Token issue, wrong secret, missing / forged token, API version, daily API limit |
| Lead | 35 | CRUD, SOQL, required fields, invalid email, unknown field, the org's status setup and default, every status settable or guarded, conversion to account / contact / opportunity, converted lead is read-only, a stage gate per status (validation rules), stage history and follow-up task automation, the "Lead Auto Update Status" flow, duplicate rules (same email, same name and company, "save anyway", different people) |
| Account | 8 | CRUD, child contacts query, cascade delete, bulk create/delete of 25, all-or-none rollback |
| Contact | 6 | Linked to account, re-parenting, required fields, invalid email, wrong parent type |
| Opportunity | 7 | Open / Closed Won / Closed Lost, forecast category, pipeline totals by stage, required fields |
| Case | 3 | Open for a customer, close (closed date), query escalated |
| Metadata | 8 | Required fields of standard objects, stage values, custom picklists |
| Access & Sharing | 9 | Per persona in `config/access.yaml` (a Standard User "sales rep"): exact object rights, field rights, no admin permissions, objects the job needs; org-wide defaults decide access to others' records; sharing a private lead gives exactly the shared access and removing it takes it away; owners have full access |
| Bulk & Volume | 4 | 200 records in one call, all-or-none rollback, Bulk API 2.0 ingest of 1,000 records and a bulk query, the Lead automation handles 200 leads in one save (bulkified triggers) |
| Products, Price Books & Quotes | 4 | Standard price required first, opportunity amount from line items, products only from the opportunity's price book, quote totals (when Quotes are on) |
| Campaigns | 3 | Lead and response counts, a lead joins once, child campaigns roll up (needs a Marketing User integration user) |
| Reports & Dashboards | 4 | The org's reports run without errors, a new report counts new records, dashboards list |
| Org Health & Limits | 9 | API, storage, async Apex, bulk and email limits have room left; every Apex class compiles; no trigger is switched off; integration user and licences |
| End-to-end flows | 1 | Lead → qualified → converted to Account, Contact, Opportunity → Qualification (Pursuit) → Closed Won |

**End-to-end use case** (`tests/integration/test_lead_to_won_deal_e2e.py`):
a web lead is captured in the org's default status and qualified through
the org's statuses. Where stages are guarded by validation rules (New →
Contacted → Nurturing → MQL → SQL → Opportunity) it is first blocked without
contact details, then given the data each rule demands. The lead is then
converted, as the Convert button does (SOAP `convertLead`), which creates the
account, the contact (the deal's contact role) and the opportunity. The
opportunity moves to Qualification (opening a Pursuit where that automation
exists) and is Closed Won. The run page shows the step log.

**Test data** is named `TestHub …` and deleted after every test, including
records the org's triggers create (stage history, pursuits). Helpers:
`sf_client.query / get_record / create / update / create_many / delete_many /
convert_lead`, the `lead_statuses`, `convert_lead` and `qualified_details` fixtures,
the `records` fixture (`records.create(...)` cleans up automatically), the
`tag` fixture with `unique_name()`, and `assert_sf_error(response, status,
errorCode, message, field)`.

**Defect found and fixed (dev org):** each Lead status change ran the Lead
automation twice (duplicate stage-history rows and follow-up tasks). Cause:
the lead assignment rule, which the REST API applies by default, saves the
lead again and the after-update trigger fired a second time with the same
old values. `LeadTriggerGuard` (remembers what each lead looked like last
time in the transaction) fixes it; `LeadTriggerTest` covers it, including a
200-lead bulk save. The same fix must be deployed to every org that has the
Lead automation.

**Screen tests** (`ui_tests/`, Playwright): the home page, the lead list,
the New Lead form's required fields, the lead page's Convert button and
status path, and the opportunity page. They sign in with the integration
user's session through Salesforce's UI bridge (no password), which needs
the connected app's **web** OAuth scope; without it they are skipped with
that instruction. They run in GitHub Actions (job `screen-tests`), and the
results appear in the portal's history as "Screen tests" runs.

## Apex testing

The **Apex** page lists the org's own Apex test classes (not those of
installed packages) with each method's last result, history and pass rate,
and every Apex class and trigger with its code coverage against
Salesforce's **75%** deployment minimum.

- Run a method, a class, a selection, or **all local tests**. Salesforce
  runs them (through the Tooling API, `runTestsAsynchronous`); the portal
  follows the job, shows progress live (per class and per method), and
  saves the results when it finishes. A run can last longer than the
  5-minute limit of a portal request: it keeps going in Salesforce and the
  portal catches up whenever someone has the site open.
- Each Apex run page shows Salesforce's message and stack trace for every
  failure, failure groups, what changed since the previous Apex run, the
  coverage the run reached per class and trigger (open a row to see the
  uncovered line numbers), re-run / re-run failed, **Abort**, and JUnit /
  CSV / JSON export.
- The overview has an Apex section: coverage per run and the latest run.
- Apex tests roll back everything they do, so they are safe on production.
- The org's integration user needs the **Author Apex** permission (give it
  through a permission set). **Settings** shows, per org, whether it has it.
- One run at a time: an Apex run and an API test run never overlap.
- **Run every test (incl. packages)** (`RunAllTestsInOrg`), **test suites**
  (the org's Apex Test Suites), single methods, classes, or all local tests.
- **Would it deploy?** A check-only deployment of the org's own classes and
  triggers with `RunLocalTests`: Salesforce compiles everything, runs the
  tests and applies its coverage rules (75% org-wide, every trigger
  covered), then rolls it all back. Nothing is changed in the org. This is
  how production orgs are checked safely.
- Classes that need recompiling, or no longer compile, are still listed
  (read from their source) and flagged.
- Coverage is from the run itself (only the chosen methods, only since the
  run started), with which test methods cover each class. If the org
  stores aggregate coverage only, or another test run overlapped, the run
  says so instead of showing misleading numbers. Parallel testing off is
  noted. **Flow coverage**: which active flows Apex tests exercise.
- Abort cancels the classes that have not started; Salesforce cannot stop
  a class that is already running, so the run page says it finishes first.
- Results arrive even when nobody has the site open (background tick).

## Automation: schedules, alerts, CI, audit

On the **Automation** page:

- **Schedules** - API suites (modules, marker), Apex (local, all, a suite)
  or a deploy check, daily on chosen days or every few hours, in any time
  zone. They start with nobody signed in (Vercel cron every minute; a
  local server ticks every 30 s). **Run now** runs one immediately.
- **Alerts** - one Slack incoming-webhook or Microsoft Teams
  workflow/incoming-webhook address (detected from the address; other
  hosts are refused). Alerts on failure and on recovery (optionally on
  success), for scheduled/CI runs or all runs. Failures already marked as
  **known issues** do not alert again.
- **CI & API tokens** (admins) - tokens for pipelines. A token can start
  runs and read results, never change setup. `scripts/ci_run.py` starts a
  run, waits, writes JUnit XML and exits non-zero when tests fail:

      TESTHUB_URL=https://... TESTHUB_TOKEN=sfth_... python scripts/ci_run.py --marker smoke
      python scripts/ci_run.py --apex            # or --deploy-check
      python scripts/ci_run.py --import-junit ui-results.xml --label "Screen tests"

  `.github/workflows/ci.yml` runs the smoke suite through the portal and
  the screen tests on every push to main, nightly and on demand (skipped
  when the secrets below are not set).
- **Known issues** (admins) - mark a failing test as known with a note or
  ticket link; it is tagged on run pages and does not trigger alerts.
- **Activity** - who signed in, started, stopped or imported runs and
  changed any setup (orgs, schedules, alerts, tokens), kept 180 days.
  Sign-in asks for a name. IP addresses are shown to admins only.

**Long suites:** API runs are split into batches of about two minutes;
each batch runs in its own request and hands the run on, so a run can last
as long as it needs (the full suite takes about 7 minutes). Stopping a run
keeps every result that finished. A test that hangs is stopped and
retried once, then recorded as an error.

## Production orgs

The portal recognises production orgs (not a sandbox and not a Developer
Edition org). On those, **tests that create, change or delete records are
skipped** with the reason, so nothing is written to live data by accident;
read-only tests and Apex tests still run. To run everything on a
production org, an admin turns on **Allow tests that create records** for
that org in Settings (for the server-environment org: set
`SF_ALLOW_PRODUCTION_WRITES=1`). Pressing **Test** on an org in Settings
records its edition and production status.

For production, use **Would it deploy?** (check-only, nothing is saved),
Apex tests (they roll back), and the read-only API modules (Org Health &
Limits, Reports, Access & Sharing object/field checks, Metadata).

## ServiceNow testing

The `servicenow/` folder is a second, self-contained pytest suite. Choose
**ServiceNow** with the switch next to the logo: Overview, Tests, Runs and the
run dialog then show this suite; schedules, Slack/Teams alerts, known issues,
the activity log and API tokens cover both platforms.

| Module | Tests | Where it runs |
|---|---|---|
| Incident Management | Table API: create, update, priority matrix; incident forms in a browser | API: website · screens: GitHub Actions |
| Change & Problem | create, open and filter change requests and problems | GitHub Actions |
| Sign-in & Navigation | sign-in, wrong password, module lists | GitHub Actions |
| Service Portal & Catalog | portal home, ordering a catalog item | GitHub Actions |
| Native ATF Suites | starts a ServiceNow ATF suite (sn_cicd API) and waits for it | website |

**Instances.** An admin adds each instance in Settings → ServiceNow
instances: URL, API user and password, optionally a separate browser-test
user and the sys_id of an ATF suite. Passwords are encrypted like the
Salesforce secrets. **Test** checks the sign-in, reads
`glide.installation.production`, and says clearly when a developer instance
is asleep (wake it at developer.servicenow.com). Without a database, the
server variables `SN_INSTANCE`, `SN_USER`, `SN_PASSWORD` (and optionally
`SN_UI_USER`, `SN_UI_PASSWORD`, `SN_ATF_SUITE_SYS_ID`) define one instance.

**Production guard.** Developer instances (devNNNN.service-now.com) are
test instances; any other instance counts as production until **Test**
shows otherwise. On production, tests marked `writes` are skipped unless
**Allow tests that create records** is on. Test records start with
`ATF-PY:`; the hourly clean-up (and the **Clean up** button) deletes ones
older than an hour that the test users created.

**Browser tests** need Chromium, which the website does not have: there they
are reported as skipped. The `servicenow-screen-tests` job in
`.github/workflows/ci.yml` runs them (secrets `SN_INSTANCE`, `SN_USER`,
`SN_PASSWORD`, `SN_UI_USER`, `SN_UI_PASSWORD`; optional variables
`TESTHUB_SN_INSTANCE_ID` and `SN_BLOCK_WRITES=1`) and sends the results to
the portal as "ServiceNow screen tests". It runs on every push to main and
from Actions → CI → **Run workflow**, not nightly, because a personal
developer instance is usually asleep then (wake it first; an asleep instance
is skipped with a warning). Locally:

    cd servicenow
    pip install playwright && python -m playwright install chromium
    python -m pytest -m ui            # reads servicenow/.env (never committed)

From CI or a script: `python scripts/ci_run.py --platform servicenow`
(add `--instance <id>`, `--modules incident`, or `--marker api`).

## 2. Salesforce Orgs and Environment Variables

**Recommended: add orgs in the portal.** Open **Settings → Salesforce orgs →
Add org**, paste the My Domain URL, API version, Consumer Key and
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
| `SETTINGS_KEY` | Recommended (set on Vercel) | Encryption key for org secrets in the database |
| `ALLOW_BROWSER_TESTS` | No (`1` on Vercel) | Lets the portal write and upload tests |
| `CLERK_PUBLISHABLE_KEY` | Recommended | Clerk sign-in: each person has their own account (see "Sign-in with Clerk") |
| `CLERK_SECRET_KEY` | With the above | Clerk secret key (server only; mark Sensitive) |
| `CLERK_ADMIN_EMAILS` | No | Emails that are always admin (for the first admin) |
| `CLERK_ALLOWED_DOMAINS` | No | Only these email domains get in, e.g. `prolifics.com` |
| `CLERK_AUTHORIZED_PARTIES` | No | Site addresses allowed to use Clerk tokens (default: the site itself) |
| `PORTAL_PASSWORD` | Optional | Shared password for everyone; only used when Clerk is not set up |
| `ADMIN_PASSWORD` | Optional | Shared admin password; only used when Clerk is not set up |
| `SF_ALLOW_PRODUCTION_WRITES` | No | `1` lets record-creating tests run when the `SF_*` org is production |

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

### Portal unit tests and CI

    python -m pytest portal_tests -q

These check org validation, secret encryption, that test processes never
receive server secrets, run-scope input checks, batching and hand-offs,
schedules, alerts, tokens, deploy checks and imported results. GitHub
Actions (`.github/workflows/ci.yml`) runs them plus the frontend lint and
build on every push and pull request. Pushes to main, the nightly run and
manual runs also test the real org when these repository secrets are set:

| Secret | For |
|---|---|
| `TESTHUB_URL`, `TESTHUB_TOKEN` | Smoke tests through the portal; sending screen-test results to it |
| `SF_LOGIN_URL`, `SF_CLIENT_ID`, `SF_CLIENT_SECRET`, `SF_API_VERSION` | Screen tests (use a sandbox or Developer Edition org) |

### Dashboard + API

Terminal 1 (project root, venv active):

    uvicorn backend.main:app --port 8000

Terminal 2:

    cd frontend
    npm install
    npm run dev

Open http://localhost:5173. Vite forwards `/api` to port 8000.
Without `DATABASE_URL` everything works except Execution History.
**Keep local runs out of the live history:** put a separate database in
`.env.development.local` (read after `.env`, git-ignored), e.g. a Neon
branch or a second database on the same Neon server. Preview deployments
should get their own `DATABASE_URL` too (Vercel: Environment Variables,
scope "Preview").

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
- **Apex** - see "Apex testing" above
- **Settings** - several named Salesforce orgs (add, edit, test the
  connection, set a default), each org's edition, production status and
  Apex permission, the production write switch, encrypted secrets, access,
  database and runtime status, and a step-by-step guide for creating the
  Salesforce app
- **Org picker** - each run targets the chosen org; history shows the org
- **Write tests in the browser** - Test cases → New test: code editor with
  live syntax check, ready-made snippets and `.py` upload. Saved in the
  database and run like repository tests, with the same fixtures. On when
  `ALLOW_BROWSER_TESTS=1` (set on Vercel); tests can also be added to the
  repository (`tests/api/<module>/test_*.py`)
- **Command menu** (`Ctrl K` or `/`): jump to pages, runs and tests, start
  module runs, switch theme. Shortcuts: `R` run tests, `G` then `D`/`R`/`T`/`A`/`E`
  to change page, `←`/`→` between runs on a run page
- Instant navigation: pages are code-split, and links prefetch their page
  and data on hover; data is cached and refreshed in the background
- Light and dark themes (solid colors), motion that respects the OS
  "reduce motion" setting, keyboard accessible, bottom tab bar on phones
- Sign-in: personal accounts with Clerk (admins are marked in Clerk), or
  the shared `PORTAL_PASSWORD` / `ADMIN_PASSWORD`; only admins manage
  orgs, schedules, alerts, tokens and browser-written tests

## 5. API

Interactive docs: `/api/docs`

| Method | Path | Description |
|---|---|---|
| GET | `/api/health` | Backend, database and Salesforce-config status (public) |
| GET | `/api/auth/session` | Whether sign-in is enabled / the caller is signed in |
| GET | `/api/config` | Environment details (no secrets) |
| GET | `/api/tests` | Test catalog with per-test history and stats |
| POST | `/api/runs` | Start a run: `{"modules": [], "nodeids": [], "marker": null, "connection_id": "3"}` |
| GET | `/api/connections` | Saved orgs (no secrets) |
| POST, PUT, DELETE | `/api/connections[/{id}]` | Add, edit, delete orgs |
| POST | `/api/connections/{id}/check` | Test a saved org's sign-in |
| POST | `/api/connections/check` | Test unsaved values |
| GET | `/api/runs?limit&offset&status&kind` | Run history (`kind`: `pytest` or `apex`) |
| GET | `/api/runs/{id}` | One run with per-test results, output and (Apex) coverage |
| POST | `/api/runs/{id}/abort` | Stop a running run (API, Apex or deploy check), keeping what finished |
| POST | `/api/runs/import` | Store results of tests run elsewhere: `{"junit_xml": "...", "kind": "ui", "label": "...", "ci_url": "https://..."}` |
| POST | `/api/apex/deploy-check` | Check-only deployment: `{"connection_id": "3", "test_level": "RunLocalTests"}` |
| GET, POST, PUT, DELETE | `/api/schedules[/{id}]` | Schedules (changes: admins); `POST /api/schedules/{id}/run` runs one now |
| GET, PUT | `/api/alerts` | Alert settings; `POST /api/alerts/test` sends a test alert |
| GET, POST, DELETE | `/api/tokens[/{id}]` | API tokens (admins) |
| GET, POST, DELETE | `/api/known-issues` | Known issues |
| GET | `/api/activity?limit&offset` | Activity log |
| GET | `/api/cron/tick` | Background work (Vercel cron; `Authorization: Bearer $CRON_SECRET` when set) |
| GET | `/api/apex?connection_id&refresh` | The org's Apex test classes and methods, code coverage, permission |
| POST | `/api/apex/runs` | Start Apex tests: `{"connection_id": "3", "tests": [{"class_id": "01p...", "methods": []}]}`, `{"run_local_tests": true}`, `{"run_all": true}` or `{"suite_ids": ["05F..."]}` |
| GET | `/api/runs/{id}/junit.xml` | JUnit XML export for CI tools |
| GET | `/api/stats?window=30&kind=pytest` | Dashboard aggregates and trend (`kind=apex` for Apex runs) |

Runs are stored in `test_runs` and `test_results`, Apex coverage in
`apex_coverage`; tables and later column additions are created
automatically on first use.

## 6. Deploy (Vercel)

One Vercel project (`salesforce-automation`, team `prolifics-si-team`)
serves both the dashboard and the API. The database is a Neon Postgres
created through the Vercel Marketplace; it sets `DATABASE_URL` and related
variables on the project automatically.

**Salesforce orgs** - add them on the live site under **Settings → Add org**.

**Salesforce settings from `.env` (optional)** - copies `SF_*` to Vercel
and redeploys (values are stored as Sensitive and never printed):

    powershell -ExecutionPolicy Bypass -File scripts\push-env-to-vercel.ps1

Run it again whenever the credentials change.

**Code changes** - the Vercel project is connected to
[Prolifics-Salesforce/salesforce-automation](https://github.com/Prolifics-Salesforce/salesforce-automation):
every push to `main` deploys the live site, and every pull request gets
its own preview link. GitHub is the source of truth; avoid deploying
from a local folder with `vercel deploy --prod`, or the live site will run
code that is not on GitHub.

**Sign-in with Clerk (recommended):** each person signs in with their own
account and sets their own password (or uses Google / Microsoft). Adding or
removing people happens in Clerk, never in Vercel.

1. Create an application at [clerk.com](https://clerk.com). Choose the
   sign-in options (email, Google, Microsoft).
2. Clerk dashboard → **Configure → Restrictions**: turn on **Restricted**
   sign-ups (only invited people can join). Optionally add your company
   domain to the allowlist.
3. Clerk dashboard → **API keys**: copy the two keys into Vercel
   (Settings → Environment Variables, Production): `CLERK_PUBLISHABLE_KEY`
   (`pk_...`) and `CLERK_SECRET_KEY` (`sk_...`, mark it Sensitive). Redeploy.
4. **Make yourself admin:** Clerk dashboard → **Users** → you → **Metadata**
   → *Public*: `{"role": "admin"}`. Everyone else is a member (can view
   results and run tests). To take someone's access away, delete or ban them
   in Clerk, or set `{"role": "none"}`.
5. **Add people:** Clerk dashboard → **Users → Invitations**. They get an
   email and choose their own password.
6. While Clerk is set up it is the only way in: `PORTAL_PASSWORD` and
   `ADMIN_PASSWORD` are ignored (the password sign-in returns 403 and old
   password sessions stop working), so they can be deleted from Vercel.

**Who is admin:** a Clerk user whose public metadata is `{"role": "admin"}`
(Clerk → Users → the person → Metadata → Public), or whose verified email is
in `CLERK_ADMIN_EMAILS`. Everyone else who can sign in is a member: they view
results and start runs, but cannot change orgs, schedules, alerts, tokens,
known issues or browser-written tests. `{"role": "none"}` (or banning or
deleting the user) takes their access away. Changes in Clerk apply within
about 30 seconds; the page re-checks the role every minute and when the tab
is reopened. Public metadata can only be set from Clerk's dashboard or
Backend API, never by the user.

A *development* Clerk instance (keys `pk_test_` / `sk_test_`) works on the
`vercel.app` address but shows a "development mode" badge and has user
limits. A *production* instance (`pk_live_` / `sk_live_`) needs a domain you
own, e.g. `testhub.yourcompany.com` pointed at Vercel (Vercel → Settings →
Domains), plus the DNS records Clerk lists. API tokens for CI keep working
either way. Settings → Access shows which sign-in is active.

**Sign-in with shared passwords:** set `PORTAL_PASSWORD` and
`ADMIN_PASSWORD` instead (mark them Sensitive), then redeploy. Without Clerk
or `ADMIN_PASSWORD`, everything that changes setup (orgs, schedules,
alerts, tokens, known issues) is locked; without Clerk or
`PORTAL_PASSWORD`, anyone with the link can view results and run tests.

The live site signs in with Clerk: the "SF TestHub" Clerk application
(development instance, invite-only; email, Google and Microsoft sign-in),
with `CLERK_PUBLISHABLE_KEY` and `CLERK_SECRET_KEY` set in Vercel, plus
`CRON_SECRET`, `SETTINGS_KEY`, `ALLOW_BROWSER_TESTS` and `DATABASE_URL`.
Clerk is the only sign-in (no portal passwords are set); admins are marked
in Clerk with public metadata `{"role": "admin"}`. Values are kept outside
the repository. Add people in the Clerk dashboard (Users →
Invitations, or Create user for test accounts).

**Also set:** `CRON_SECRET` (any long random value; Vercel sends it with
its cron calls, so nobody else can trigger the background tick), and
optionally `ALERT_WEBHOOK_URL` instead of saving the alert address in
Settings.

**Limits:** none for run length: API runs are batched across requests,
and Apex runs and deploy checks are executed by Salesforce (the portal stops
following one after two hours). One run at a time.

## Security

- Org client secrets are encrypted at rest (Fernet, key from `SETTINGS_KEY`)
  and are write-only: the API never returns them.
- Login URLs must be `https://*.salesforce.com`, so the server only ever
  sends credentials to Salesforce.
- Browser-written tests run as Python on the server: only admins (Clerk
  role `admin`, or `ADMIN_PASSWORD`) can write them. Test processes get the selected org's
  credentials but not the database URL or other server secrets (AWS keys,
  tokens, passwords). To turn the editor off, remove `ALLOW_BROWSER_TESTS`
  on Vercel and redeploy.

- Never commit `.env`, `.env.local`, Salesforce credentials, access tokens
  or private keys (all are in `.gitignore` and `.vercelignore`).
- Clerk sessions are checked on every request: the token comes only in the
  `X-Clerk-Token` header (never a cookie, so other sites cannot act with
  someone's session); its signature (Clerk's public keys, RS256), issuer,
  expiry, site (`azp`) and session (`sid`) are verified. The role is read
  from Clerk (cached 30 s). If Clerk is unreachable, a profile seen in the
  last 10 minutes is used; otherwise nobody gets in (fails closed). Admin
  emails and allowed domains count only when the email is verified. Each
  Clerk sign-in is recorded in the activity log. Clerk keys are never given
  to test processes. Password sign-in is off while Clerk is set up.
- Without Clerk or `ADMIN_PASSWORD`, setup changes are locked for everyone;
  without Clerk or `PORTAL_PASSWORD`, anyone with the URL can view results
  and run tests. Prefer a sandbox org.
- API tokens are stored hashed, shown once, act as members (never admins),
  and can be revoked; every use is in the activity log.
- Alerts only go to Slack or Microsoft Teams webhook hosts over https.
- On production orgs, tests that write records are skipped unless an admin
  allows them for that org.
