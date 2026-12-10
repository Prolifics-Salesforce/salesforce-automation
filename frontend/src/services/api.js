
const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000";

// Check backend connection
export async function checkBackendHealth() {
  try {
    const response = await fetch(`${API_BASE_URL}/health`);

    if (!response.ok) {
      throw new Error("Backend health check failed");
    }

    return await response.json();

  } catch (error) {
    console.error("Backend connection error:", error);
    return null;
  }
}

// Execute all Pytest scripts
export async function runAllTests() {
  try {
    const response = await fetch(`${API_BASE_URL}/tests/run-all`, {
      method: "POST"
    });

    if (!response.ok) {
      throw new Error("Test execution request failed");
    }

    return await response.json();

  } catch (error) {
    console.error("Test execution error:", error);
    throw error;
  }
}
