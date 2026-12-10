# SF TestHub - Dashboard

React (Vite) dashboard for the Salesforce test automation framework.
It shows backend/database status, runs the full test suite, shows per-test
results and the execution history stored in the database.

See the main [README](../README.md) for setup, environment variables and
deployment.

## Development

Start the API first (from the project root):

    uvicorn backend.main:app --port 8000

Then:

    npm install
    npm run dev      # http://localhost:5173, /api is proxied to port 8000
    npm run build    # production build into dist/
    npm run lint     # oxlint

## Configuration

API calls go to `/api` on the same site, so no configuration is needed
locally or on Vercel. To use an API hosted elsewhere, create `.env` from
`.env.example` and set `VITE_API_BASE_URL` (build-time variable).

## Files

    src/App.jsx           Dashboard UI
    src/App.css           Styles
    src/services/api.js   API client (health, run tests, run history)
    vite.config.js        Dev-server proxy for /api
