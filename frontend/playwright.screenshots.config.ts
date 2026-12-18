/**
 * Playwright settings for capturing the README screenshots (docs/screenshots/): the e2e settings in playwright.config.ts
 * (its own backend with the test-only fixture switch, so no request reaches Groq, and its own Vite server), but only
 * e2e/screenshots.capture.ts, at a 1440 × 1000 desktop size (tall enough that the sticky coach panel is never cut off).
 * `make e2e` never runs that file (it matches *.spec.ts only).
 * Part of: UI tests (eval), documentation. Run: npx playwright test --config playwright.screenshots.config.ts
 */
import { defineConfig, devices } from '@playwright/test'
import base from './playwright.config'

export default defineConfig({
  ...base,
  testMatch: 'screenshots.capture.ts',
  projects: [{ name: 'desktop', use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 1000 } } }],
})
