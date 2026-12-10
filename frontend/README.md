# SF TestHub - Dashboard

React (Vite) test portal for the Salesforce test automation framework:
dashboard with trends, run history and run details, test catalog with
per-test history, targeted runs, exports, light/dark themes.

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

## Structure

    src/App.jsx                 Router and sign-in gate
    src/main.jsx                Entry point (applies saved theme)
    src/context/PortalContext   App state: health, session, active run, toasts, theme
    src/lib/api.js              API client
    src/lib/format.js           Date, duration, CSV and download helpers
    src/lib/status.js           Run/test status definitions and chart series
    src/components/             Layout, run dialog, charts, badges, shared UI
    src/pages/                  Dashboard, Runs, RunDetail, Tests, Settings, Login
    src/styles/tokens.css       Design tokens (solid colors, light + dark)
    src/styles/app.css          Component styles

Routes: `/`, `/runs`, `/runs/:id`, `/tests`, `/settings`. On Vercel, all
non-API paths fall back to `index.html` (see `vercel.json`).
