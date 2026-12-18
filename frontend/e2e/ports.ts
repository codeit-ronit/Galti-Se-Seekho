/**
 * Ports for the browser smoke tests (make e2e). They differ from `make dev` (API 8000, Vite 5173), so the suite can
 * run while a dev server is open and never talks to it.
 * Part of: UI tests (eval). Read by playwright.config.ts and e2e/vite.config.ts.
 */

/** The e2e backend (uvicorn with the test-only fixture switch). */
export const API_PORT = 8787

/** The e2e Vite server, which proxies /api to API_PORT. */
export const UI_PORT = 5187
