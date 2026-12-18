/**
 * Vite settings for the browser smoke tests (make e2e): the app's own vite.config.ts with the e2e ports, its own
 * dependency cache, and no hot reload or file watching, so an edit made elsewhere while the suite runs never reloads
 * the page under test and never disturbs a running `make dev`.
 * Part of: UI tests (eval). Started by playwright.config.ts; proxies /api to the e2e backend (e2e/ports.ts).
 */
import { mergeConfig } from 'vite'
import base from '../vite.config'
import { API_PORT, UI_PORT } from './ports'

export default mergeConfig(base, {
  cacheDir: 'node_modules/.vite-e2e',
  server: {
    host: '127.0.0.1',
    port: UI_PORT,
    strictPort: true,
    hmr: false,
    watch: null,
    proxy: { '/api': `http://127.0.0.1:${API_PORT}` },
  },
})
