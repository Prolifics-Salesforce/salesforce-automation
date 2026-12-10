import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // Local dev: forward API calls to the FastAPI server
    // (run: uvicorn backend.main:app --port 8000 from the project root)
    proxy: {
      '/api': 'http://127.0.0.1:8000',
    },
  },
})
