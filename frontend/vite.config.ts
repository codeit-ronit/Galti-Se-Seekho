/**
 * Vite configuration for the UI dev server, the build and the component tests (Vitest in jsdom).
 * Part of: UI tooling. Talks to the FastAPI backend: requests to /api are proxied to port 8000. Tests never call it.
 */
import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // `make dev` shares one terminal between the API and Vite; clearing it would hide uvicorn's errors.
  clearScreen: false,
  server: {
    port: 5173,
    // Fail if 5173 is taken instead of silently moving to another port and opening the wrong app (decision D14).
    strictPort: true,
    // 127.0.0.1, not localhost: uvicorn listens on IPv4 by default, and Node may resolve localhost to IPv6.
    proxy: { '/api': 'http://127.0.0.1:8000' },
  },
  test: {
    // Component tests sit next to the files they test and run in a simulated browser page.
    environment: 'jsdom',
    include: ['src/**/*.test.{ts,tsx}'],
  },
})
