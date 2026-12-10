# Salesforce Test Automation Framework

A modular Salesforce API automation framework built using
Python and Pytest.

## Technology Stack

- Python
- Pytest
- Requests
- Salesforce REST API
- Salesforce OAuth 2.0
- Allure Reporting

## Initial Setup

Create a virtual environment:

    python -m venv .venv

Activate on Windows:

    .venv\Scripts\activate

Install dependencies:

    pip install -r requirements.txt

Copy .env.example to .env and configure local
Salesforce credentials securely.

## Run Tests

Run all API tests:

    python -m pytest tests/api

Run Lead tests:

    python -m pytest tests/api/lead

Generate JUnit report:

    python -m pytest tests/api --junitxml=reports/results.xml

## Architecture

The framework separates:

- Authentication
- API communication
- Salesforce object services
- Metadata management
- Test data
- Validation
- Reporting

## Security

Never commit .env files, Salesforce credentials,
access tokens or private keys to Git.

## Web Dashboard and API

- `frontend/` - React (Vite) dashboard
- `backend/` - FastAPI app: `/api/health`, `/api/tests/run-all`,
  `/api/runs`, `/api/runs/{id}` (docs at `/api/docs`)
- `api/index.py` - Vercel serverless entry point for the FastAPI app
- Test runs and per-test results are stored in Postgres (Neon)

### Run locally

    .venv\Scripts\activate
    uvicorn backend.main:app --port 8000

In a second terminal:

    cd frontend
    npm install
    npm run dev

Open http://localhost:5173 (Vite proxies `/api` to port 8000).
Without `DATABASE_URL` in `.env`, everything works except history.

## Deploy (Vercel)

Production: https://salesforce-automation-omega.vercel.app

One project serves both the dashboard and the API (see `vercel.json`).
Database variables come from the Neon integration. To copy the
Salesforce settings from your local `.env` to Vercel and redeploy:

    powershell -ExecutionPolicy Bypass -File scripts\push-env-to-vercel.ps1

To deploy code changes, from the project root:

    vercel deploy --prod --yes --project salesforce-automation --scope prolifics-si-team
