// In production the API is served from the same Vercel deployment at /api.
// In local dev, Vite proxies /api to the FastAPI server (see vite.config.js).
// Set VITE_API_BASE_URL only to point at an API hosted elsewhere.
const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || "") + "/api";

async function request(path, options) {
  const response = await fetch(`${API_BASE_URL}${path}`, options);

  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const body = await response.json();
      if (body?.detail) detail = body.detail;
    } catch {
      // response was not JSON
    }
    throw new Error(detail);
  }

  return response.json();
}

// Check backend connection (returns null when unreachable)
export async function checkBackendHealth() {
  try {
    return await request("/health");
  } catch (error) {
    console.error("Backend connection error:", error);
    return null;
  }
}

// Execute all Pytest scripts and store the run
export function runAllTests() {
  return request("/tests/run-all", { method: "POST" });
}

// Test-run history from the database
export function listRuns(limit = 20) {
  return request(`/runs?limit=${limit}`);
}

export function getRun(id) {
  return request(`/runs/${id}`);
}
