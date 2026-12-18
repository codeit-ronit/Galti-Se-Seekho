/**
 * Inspector drawer, "How the AI decided" (spec 4.9): the session's decision records for an evaluator. Off by default:
 * screens/Session.tsx mounts it only when the student or evaluator opens it.
 * Part of: UI (inspector). Talks to api.ts (SessionClient.getInspector, GET /api/sessions/{id}/inspector) and i18n.ts;
 * uses the bottom sheet from components/ThinkingMap.tsx on phones.
 * Layout: a drawer fixed to the right on desktop (the page beside it stays usable); a bottom sheet on phones.
 * It shows only what the route returns, drawn generically: each top-level field is a section, nested objects are
 * term lists and lists are numbered. Field names are shown as the server sends them, with underscores as spaces.
 * Values are plain React text (never HTML), and very deep or very long data is cut short with a note.
 * The server switches the route off unless config.yaml turns it on; then the drawer says the record isn't available.
 */
import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from 'react'
import type { SessionClient } from '../api'
import { useT } from '../i18n'
import { BottomSheet, useIsDesktop } from './ThinkingMap'

/** Deepest nesting drawn; anything deeper is shown as compact text. */
const MAX_DEPTH = 4
/** Most items drawn from one list; the rest are counted. */
const MAX_ITEMS = 25
/** Longest compact text for data past MAX_DEPTH. */
const MAX_COMPACT = 160

/** What the drawer is showing: loading, the record, or a failure. */
type Load = { kind: 'loading' } | { kind: 'ready'; data: unknown } | { kind: 'failed' }

type InspectorProps = {
  client: SessionClient
  /** The view's version: the record is fetched again whenever the session moves on. */
  version: number
  onClose: () => void
}

/** The drawer (desktop) or sheet (phones) holding the decision record. */
export default function Inspector({ client, version, onClose }: InspectorProps) {
  const desktop = useIsDesktop()
  const headingId = useId()
  const body = <InspectorBody client={client} version={version} headingId={headingId} onClose={onClose} />
  if (!desktop) {
    return (
      <BottomSheet labelledBy={headingId} onClose={onClose}>
        {body}
      </BottomSheet>
    )
  }
  return (
    <aside
      aria-labelledby={headingId}
      onKeyDown={(event) => {
        if (event.key === 'Escape') onClose()
      }}
      className="fixed inset-y-0 right-0 z-20 w-drawer overflow-y-auto border-l border-line bg-surface px-card py-4 shadow-raised"
    >
      {body}
    </aside>
  )
}

type BodyProps = { client: SessionClient; version: number; headingId: string; onClose: () => void }

/** Heading, close and refresh, then the record (or its loading or failed state). */
function InspectorBody({ client, version, headingId, onClose }: BodyProps) {
  const t = useT()
  const [load, setLoad] = useState<Load>({ kind: 'loading' })
  const headingRef = useRef<HTMLHeadingElement>(null)
  const request = useRef(0) // only the latest request may update the drawer

  /** Fetches the record; an older reply that arrives late is dropped. */
  const fetchRecord = useCallback(() => {
    const id = ++request.current
    setLoad({ kind: 'loading' })
    client.getInspector().then(
      (data) => {
        if (request.current === id) setLoad({ kind: 'ready', data })
      },
      () => {
        if (request.current === id) setLoad({ kind: 'failed' })
      },
    )
  }, [client])

  useEffect(() => headingRef.current?.focus(), [])
  useEffect(() => {
    fetchRecord()
    return () => {
      request.current += 1 // a reply after closing or a version change is dropped
    }
  }, [fetchRecord, version])

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 id={headingId} ref={headingRef} tabIndex={-1} className="text-heading font-semibold outline-none">
            {t('inspector.title')}
          </h2>
          <p className="mt-1 text-small text-ink-muted">{t('inspector.note')}</p>
        </div>
        <button type="button" aria-label={t('common.close')} onClick={onClose} className="btn-icon">
          <CloseIcon />
        </button>
      </div>
      <div>
        <button type="button" onClick={fetchRecord} aria-disabled={load.kind === 'loading' || undefined} className="btn-quiet">
          {t('inspector.refresh')}
        </button>
      </div>
      <div role="status" className="text-small">
        {load.kind === 'loading' && <span className="text-ink-muted">{t('session.loading')}</span>}
        {load.kind === 'failed' && t('inspector.failed')}
      </div>
      {load.kind === 'ready' && <Record data={load.data} />}
    </div>
  )
}

/** The record: one section per top-level field, or "Nothing recorded yet." when it is empty. */
function Record({ data }: { data: unknown }) {
  const t = useT()
  if (!isObject(data)) {
    if (data === null || data === undefined) return <p className="text-small text-ink-muted">{t('inspector.empty')}</p>
    return <Value value={data} depth={0} />
  }
  const entries = Object.entries(data)
  if (entries.length === 0) return <p className="text-small text-ink-muted">{t('inspector.empty')}</p>
  return (
    <div className="flex flex-col gap-4">
      {entries.map(([key, value]) => (
        <section key={key} className="flex flex-col gap-1 border-t border-line pt-3">
          <h3 className="text-small font-semibold">{fieldName(key)}</h3>
          <Value value={value} depth={1} />
        </section>
      ))}
    </div>
  )
}

/** One value, drawn by its shape: text, a term list (object) or a numbered list (array). */
function Value({ value, depth }: { value: unknown; depth: number }): ReactNode {
  const t = useT()
  if (value === null || value === undefined) return <span className="text-small text-ink-muted">{t('inspector.none')}</span>
  if (typeof value === 'boolean') return <span className="text-small">{value ? t('inspector.yes') : t('inspector.no')}</span>
  if (typeof value === 'string' || typeof value === 'number') {
    return <span className="text-small break-words whitespace-pre-wrap">{String(value)}</span>
  }
  if (depth > MAX_DEPTH) return <span className="text-small break-all text-ink-muted">{compact(value)}</span>
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="text-small text-ink-muted">{t('inspector.none')}</span>
    const shown = value.slice(0, MAX_ITEMS)
    return (
      <>
        <ol className="flex list-decimal flex-col gap-1.5 pl-5">
          {shown.map((item, index) => (
            <li key={index} className="text-small">
              <Value value={item} depth={depth + 1} />
            </li>
          ))}
        </ol>
        {value.length > shown.length && <p className="text-tiny text-ink-muted">{t('inspector.more', { n: value.length - shown.length })}</p>}
      </>
    )
  }
  if (isObject(value)) {
    const entries = Object.entries(value)
    if (entries.length === 0) return <span className="text-small text-ink-muted">{t('inspector.none')}</span>
    const shown = entries.slice(0, MAX_ITEMS)
    return (
      <>
        <dl className="grid grid-cols-[minmax(0,auto)_minmax(0,1fr)] gap-x-3 gap-y-1">
          {shown.map(([key, item]) => (
            <div key={key} className="contents">
              <dt className="text-small text-ink-muted">{fieldName(key)}</dt>
              <dd className="min-w-0">
                <Value value={item} depth={depth + 1} />
              </dd>
            </div>
          ))}
        </dl>
        {entries.length > shown.length && <p className="text-tiny text-ink-muted">{t('inspector.more', { n: entries.length - shown.length })}</p>}
      </>
    )
  }
  return null // functions and symbols never arrive in JSON
}

/** True for a plain JSON object (not an array or null). */
function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

/** A field name as the server sends it, with underscores shown as spaces and a capital first letter. */
function fieldName(key: string): string {
  const spaced = key.replace(/_/g, ' ')
  return spaced.charAt(0).toUpperCase() + spaced.slice(1)
}

/** Deep data as one line of JSON, cut short. */
function compact(value: unknown): string {
  const text = JSON.stringify(value) ?? ''
  return text.length > MAX_COMPACT ? `${text.slice(0, MAX_COMPACT)}…` : text
}

/** Cross for Close; the button carries the label. */
function CloseIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.75}
      strokeLinecap="round"
      aria-hidden="true"
      focusable="false"
      className="size-4 shrink-0"
    >
      <path d="M6 6l12 12M18 6 6 18" />
    </svg>
  )
}
