/**
 * Playwright settings for the browser smoke tests (make e2e; IMPLEMENTATION.md 16.1, decision D36): Chromium at a
 * desktop size and a phone size.
 * Part of: UI tests (eval). Starts its own backend and its own Vite server (ports in e2e/ports.ts, apart from
 * `make dev`), runs e2e/*.spec.ts one test at a time, then stops both servers.
 * The backend runs with the test-only switch GSS_E2E_FIXTURE_REPLIES=1 (backend/app/config.py and llm.py): every model
 * call answers from the labelled replies in eval/fixtures/model_replies.yaml, so no request reaches Groq, and the rate
 * limits are lifted for that process. GROQ_API_KEY is set to a placeholder, so the real key in .env is never loaded.
 * Failure screenshots go to the system temp folder, not the repository.
 */
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { defineConfig, devices } from '@playwright/test'
import { API_PORT, UI_PORT } from './e2e/ports'

export default defineConfig({
  testDir: './e2e',
  testMatch: '*.spec.ts',
  outputDir: join(tmpdir(), 'galti-se-seekho-e2e'),
  // One backend and one session store: the tests run one at a time, in file order.
  workers: 1,
  fullyParallel: false,
  retries: 0,
  forbidOnly: true,
  timeout: 120_000,
  expect: { timeout: 15_000 },
  reporter: 'list',
  use: {
    baseURL: `http://127.0.0.1:${UI_PORT}`,
    // The reduced-motion preference the app honours: no entrance animations or smooth scrolling to wait for.
    reducedMotion: 'reduce',
    screenshot: 'only-on-failure',
  },
  projects: [
    { name: 'desktop', use: { ...devices['Desktop Chrome'] } },
    { name: 'phone', use: { ...devices['Pixel 7'] } },
  ],
  webServer: [
    {
      command: `../backend/.venv/bin/uvicorn app.main:app --app-dir ../backend --host 127.0.0.1 --port ${API_PORT}`,
      url: `http://127.0.0.1:${API_PORT}/api/health`,
      env: { GSS_E2E_FIXTURE_REPLIES: '1', GROQ_API_KEY: 'e2e-placeholder-not-a-key' },
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: 'npx vite --config e2e/vite.config.ts',
      url: `http://127.0.0.1:${UI_PORT}`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
})
