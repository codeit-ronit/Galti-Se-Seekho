/**
 * Frontend entry point: loads the two self-hosted fonts and the design tokens, and mounts the React app into #root.
 * Part of: UI. Talks to App.tsx, index.css and the @fontsource packages (Inter for text, Source Serif 4 with optical
 * sizes for display headings), which Vite bundles with the app: no font is fetched from a CDN.
 */
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource-variable/inter/wght.css'
import '@fontsource-variable/source-serif-4/opsz.css'
import App from './App'
import './index.css'

const rootElement = document.getElementById('root')
if (!rootElement) throw new Error('index.html is missing the #root element')

createRoot(rootElement).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
