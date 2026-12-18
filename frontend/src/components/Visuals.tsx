/**
 * Visuals: the concrete representations a tutoring move can carry (REPRESENT and STEP_DOWN), drawn only from the
 * move's structured payload, never from its wording.
 * Part of: UI (tutoring). Used by components/BreakSheet.tsx; talks to i18n.ts (text alternatives) and
 * components/MathInput.tsx (maths labels).
 * Kinds: zero_groups, zero_product, area_square, signed_number_line, balance (text sides, or boxes and marbles
 * counted), number_line_hops, sample_space_grid and compare_squares. The payloads are the `visual` fields of the
 * representations in backend/data/misconceptions.yaml, which backend/app/tutor.py passes through unchanged; each uses
 * its representation's fixed numbers from the templates.yaml wording and never shows the private answer.
 * parseVisual checks every field. A payload that does not fit, or a bare {kind} with no data (what STEP_DOWN sends
 * today), draws nothing, so the text question stands alone and no number is made up.
 * Accessibility: each drawing is hidden from screen readers and a visually hidden caption says the same thing in
 * words. Colour never carries meaning alone (a marked outcome also carries a tick). Motion is a short rise, and hops
 * appear one after another; the reduced-motion rule in index.css switches both off, delays included.
 */
import type { ReactNode } from 'react'
import { useT, type Translate } from '../i18n'
import { MathText } from './MathInput'

// Payload shapes. Limits keep a drawing small and readable whatever the server sends.

const MAX_TEXT = 24 // characters in one label
const MAX_ROWS = 4
const MAX_BOXES = 12
const MAX_EACH = 9
const MAX_SPAN = 40 // integers on a number line
const MAX_MARKS = 8
const MAX_TERMS = 8
const MAX_OUTCOMES = 36

/** Rows of boxes, each holding the same number of counters (0 for the zero-quantity story). */
type ZeroGroups = { kind: 'zero_groups'; rows: { label: string; boxes: number; each: number }[] }
/** Factors multiplied together, and their product. */
type ZeroProduct = { kind: 'zero_product'; factors: string[]; product: string }
/** A square of side a + b, cut into four labelled parts: cells[row][column]. */
type AreaSquare = { kind: 'area_square'; side: [string, string]; cells: [[string, string], [string, string]] }
/** A number line with labelled marks and optional jumps. */
type NumberLine = {
  kind: 'signed_number_line'
  min: number
  max: number
  marks: { at: number; label: string }[]
  hops: { from: number; to: number }[]
}
/** What one pan holds: a label (a side of an equation), or boxes and marbles counted (drawn as objects). */
type BalanceSide = string | { boxes: number; marbles: number }
/** A level balance: the two sides of an equation. */
type Balance = { kind: 'balance'; left: BalanceSide; right: BalanceSide }
/** Terms of a sequence with the same jump between neighbours. */
type SequenceHops = { kind: 'number_line_hops'; terms: string[]; step: string }
/** Every outcome as a tile; the marked ones are the event. */
type SampleSpace = { kind: 'sample_space_grid'; outcomes: string[]; marked: string[]; columns: number }
/** Whole numbers, each to be squared and compared with a target (positive and negative inputs side by side). */
type CompareSquares = { kind: 'compare_squares'; inputs: number[]; target: number }

/** A payload that can be drawn. */
export type VisualPayload = ZeroGroups | ZeroProduct | AreaSquare | NumberLine | Balance | SequenceHops | SampleSpace | CompareSquares

/** True for a plain object. */
function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

/** A short label from a string or a finite number, or null. */
function label(value: unknown): string | null {
  if (typeof value === 'number' && Number.isFinite(value)) return String(value)
  if (typeof value !== 'string') return null
  const text = value.trim()
  return text !== '' && text.length <= MAX_TEXT ? text : null
}

/** A whole number within [low, high], or null. */
function whole(value: unknown, low: number, high: number): number | null {
  return typeof value === 'number' && Number.isInteger(value) && value >= low && value <= high ? value : null
}

/** A list of labels of length [1, max], or null if any item is not a label. */
function labels(value: unknown, max: number): string[] | null {
  if (!Array.isArray(value) || value.length === 0 || value.length > max) return null
  const items = value.map(label)
  return items.every((item): item is string => item !== null) ? items : null
}

/** One pan of a balance: a label, or {boxes, marbles} with at least one object; null if neither. */
function balanceSide(value: unknown): BalanceSide | null {
  if (!isRecord(value)) return label(value)
  const boxes = value.boxes === undefined ? 0 : whole(value.boxes, 0, MAX_BOXES)
  const marbles = value.marbles === undefined ? 0 : whole(value.marbles, 0, MAX_BOXES)
  return boxes !== null && marbles !== null && boxes + marbles > 0 ? { boxes, marbles } : null
}

/** Checks a structured payload against the shapes above; null when it cannot be drawn. */
export function parseVisual(payload: unknown): VisualPayload | null {
  if (!isRecord(payload)) return null
  switch (payload.kind) {
    case 'zero_groups': {
      if (!Array.isArray(payload.rows) || payload.rows.length === 0 || payload.rows.length > MAX_ROWS) return null
      const rows = payload.rows.map((row) => {
        if (!isRecord(row)) return null
        const name = label(row.label)
        const boxes = whole(row.boxes, 1, MAX_BOXES)
        const each = whole(row.each, 0, MAX_EACH)
        return name !== null && boxes !== null && each !== null ? { label: name, boxes, each } : null
      })
      return rows.every((row) => row !== null) ? { kind: 'zero_groups', rows } : null
    }
    case 'zero_product': {
      const factors = labels(payload.factors, 4)
      const product = label(payload.product)
      return factors !== null && product !== null ? { kind: 'zero_product', factors, product } : null
    }
    case 'area_square': {
      const side = labels(payload.side, 2)
      const top = Array.isArray(payload.cells) ? labels(payload.cells[0], 2) : null
      const bottom = Array.isArray(payload.cells) ? labels(payload.cells[1], 2) : null
      if (side?.length !== 2 || top?.length !== 2 || bottom?.length !== 2) return null
      return { kind: 'area_square', side: [side[0], side[1]], cells: [[top[0], top[1]], [bottom[0], bottom[1]]] }
    }
    case 'signed_number_line': {
      const min = whole(payload.min, -100, 100)
      const max = whole(payload.max, -100, 100)
      if (min === null || max === null || max <= min || max - min > MAX_SPAN) return null
      const onLine = (value: unknown) => whole(value, min, max)
      const marks = Array.isArray(payload.marks) ? payload.marks.slice(0, MAX_MARKS) : []
      const hops = Array.isArray(payload.hops) ? payload.hops.slice(0, MAX_MARKS) : []
      const markList = marks.map((mark) => {
        const at = isRecord(mark) ? onLine(mark.at) : null
        return at === null ? null : { at, label: (isRecord(mark) && label(mark.label)) || formatNumber(at) }
      })
      const hopList = hops.map((hop) => {
        const from = isRecord(hop) ? onLine(hop.from) : null
        const to = isRecord(hop) ? onLine(hop.to) : null
        return from !== null && to !== null && from !== to ? { from, to } : null
      })
      if (!markList.every((mark) => mark !== null) || !hopList.every((hop) => hop !== null)) return null
      return { kind: 'signed_number_line', min, max, marks: markList, hops: hopList }
    }
    case 'balance': {
      const left = balanceSide(payload.left)
      const right = balanceSide(payload.right)
      return left !== null && right !== null ? { kind: 'balance', left, right } : null
    }
    case 'number_line_hops': {
      const terms = labels(payload.terms, MAX_TERMS)
      const step = label(payload.step)
      return terms !== null && terms.length >= 2 && step !== null ? { kind: 'number_line_hops', terms, step } : null
    }
    case 'sample_space_grid': {
      const outcomes = labels(payload.outcomes, MAX_OUTCOMES)
      const marked = Array.isArray(payload.marked) && payload.marked.length === 0 ? [] : labels(payload.marked, MAX_OUTCOMES)
      const columns = payload.columns === undefined ? 6 : whole(payload.columns, 1, 6)
      if (outcomes === null || marked === null || columns === null) return null
      if (!marked.every((item) => outcomes.includes(item))) return null
      return { kind: 'sample_space_grid', outcomes, marked, columns }
    }
    case 'compare_squares': {
      const inputs = Array.isArray(payload.inputs) && payload.inputs.length <= MAX_TERMS ? payload.inputs.map((n) => whole(n, -99, 99)) : []
      const target = whole(payload.target, 0, 9999)
      if (inputs.length < 2 || target === null || !inputs.every((n) => n !== null)) return null
      return { kind: 'compare_squares', inputs, target }
    }
    default:
      return null
  }
}

/** A number as shown: a true minus sign for negatives. */
function formatNumber(value: number): string {
  return value < 0 ? `−${Math.abs(value)}` : String(value)
}

/** The words that say what a drawing shows, for screen readers. */
export function describeVisual(visual: VisualPayload, t: Translate): string {
  const list = (items: string[]) => items.join(', ')
  switch (visual.kind) {
    case 'zero_groups':
      return visual.rows
        .map((row) => t(row.each === 0 ? 'visual.rowEmpty' : 'visual.rowFilled', { label: row.label, boxes: row.boxes, each: row.each }))
        .join(' ')
    case 'zero_product':
      return t('visual.product', { factors: visual.factors.join(' × '), product: visual.product })
    case 'area_square':
      return t('visual.area', { a: visual.side[0], b: visual.side[1], cells: list(visual.cells.flat()) })
    case 'signed_number_line': {
      const parts = [t('visual.numberLine', { min: formatNumber(visual.min), max: formatNumber(visual.max) })]
      if (visual.marks.length > 0) parts.push(t('visual.marked', { items: list(visual.marks.map((mark) => mark.label)) }))
      for (const hop of visual.hops) parts.push(t('visual.hop', { from: formatNumber(hop.from), to: formatNumber(hop.to) }))
      return parts.join(' ')
    }
    case 'balance':
      return t('visual.balance', { left: describeSide(visual.left, t), right: describeSide(visual.right, t) })
    case 'number_line_hops':
      return t('visual.hops', { terms: list(visual.terms), step: visual.step })
    case 'sample_space_grid': {
      const parts = [t('visual.sampleSpace', { total: visual.outcomes.length, outcomes: list(visual.outcomes) })]
      if (visual.marked.length > 0) parts.push(t('visual.marked', { items: list(visual.marked) }))
      return parts.join(' ')
    }
    case 'compare_squares':
      return t('visual.compareSquares', { inputs: list(visual.inputs.map(formatNumber)), target: formatNumber(visual.target) })
  }
}

/** One pan in words: its label, or its boxes and marbles counted. */
function describeSide(side: BalanceSide, t: Translate): string {
  if (typeof side === 'string') return side
  if (side.boxes > 0 && side.marbles > 0) return t('visual.boxesMarbles', { boxes: side.boxes, marbles: side.marbles })
  return side.boxes > 0 ? t('visual.boxes', { boxes: side.boxes }) : t('visual.marbles', { marbles: side.marbles })
}

/** Draws a move's visual payload, or nothing when the payload cannot be drawn. */
export default function Visual({ payload }: { payload: unknown }) {
  const t = useT()
  const visual = parseVisual(payload)
  if (visual === null) return null
  return (
    <figure className="m-0 animate-rise rounded-field bg-paper-deep p-4">
      <div aria-hidden="true">{drawing(visual)}</div>
      <figcaption className="sr-only">{describeVisual(visual, t)}</figcaption>
    </figure>
  )
}

/** The drawing for one payload. */
function drawing(visual: VisualPayload): ReactNode {
  switch (visual.kind) {
    case 'zero_groups':
      return <ZeroGroupsDrawing visual={visual} />
    case 'zero_product':
      return <ZeroProductDrawing visual={visual} />
    case 'area_square':
      return <AreaSquareDrawing visual={visual} />
    case 'signed_number_line':
      return <NumberLineDrawing visual={visual} />
    case 'balance':
      return <BalanceDrawing visual={visual} />
    case 'number_line_hops':
      return <HopsDrawing visual={visual} />
    case 'sample_space_grid':
      return <SampleSpaceDrawing visual={visual} />
    case 'compare_squares':
      return <CompareSquaresDrawing visual={visual} />
  }
}

// Drawings. Plain shapes on the design tokens; every label is plain text or MathText, never HTML from the payload.

/** Rows of boxes; each box shows its counters as dots (none for an empty box). */
function ZeroGroupsDrawing({ visual }: { visual: ZeroGroups }) {
  return (
    <div className="flex flex-col gap-3">
      {visual.rows.map((row) => (
        <div key={row.label} className="flex items-center gap-3">
          <span className="w-6 shrink-0 text-small font-semibold text-ink-muted">{row.label}</span>
          <div className="flex flex-wrap gap-1.5">
            {Array.from({ length: row.boxes }, (_, box) => (
              <span key={box} className="flex size-8 flex-wrap content-center justify-center gap-0.5 rounded-chip border-2 border-edge bg-surface p-0.5">
                {Array.from({ length: row.each }, (_, dot) => (
                  <span key={dot} className="size-1.5 rounded-pill bg-ink" />
                ))}
              </span>
            ))}
          </div>
        </div>
      ))}
    </div>
  )
}

/** Factor cards multiplied together, equal to the product. */
function ZeroProductDrawing({ visual }: { visual: ZeroProduct }) {
  return (
    <div className="flex flex-wrap items-center gap-2 text-math">
      {visual.factors.map((factor, index) => (
        <span key={index} className="flex items-center gap-2">
          {index > 0 && <span className="text-ink-muted">×</span>}
          <span className="rounded-field border border-edge bg-surface px-3 py-1">
            <MathText text={factor.includes(' ') ? `(${factor})` : factor} />
          </span>
        </span>
      ))}
      <span className="text-ink-muted">=</span>
      <span className="rounded-field border border-edge bg-surface px-3 py-1">
        <MathText text={visual.product} />
      </span>
    </div>
  )
}

/** Grid tracks for the a and b parts: in proportion when both are positive numbers, otherwise a drawn twice b. */
function areaTracks(a: string, b: string): string {
  const size = (text: string) => Number(text)
  const [x, y] = [size(a), size(b)]
  return x > 0 && y > 0 && x <= 100 && y <= 100 ? `${x}fr ${y}fr` : '2fr 1fr'
}

/** A square of side a + b, its parts in proportion (when the sides are numbers), each of the four parts labelled. */
function AreaSquareDrawing({ visual }: { visual: AreaSquare }) {
  const [a, b] = visual.side
  const tracks = areaTracks(a, b)
  return (
    <div className="grid w-full max-w-64 gap-1 text-small" style={{ gridTemplateColumns: `1.5rem ${tracks}`, gridTemplateRows: '1.5rem auto' }}>
      <span />
      <span className="text-center"><MathText text={a} /></span>
      <span className="text-center"><MathText text={b} /></span>
      <span className="grid place-items-center" style={{ gridTemplateRows: tracks }}>
        <MathText text={a} />
        <MathText text={b} />
      </span>
      <div className="col-span-2 grid aspect-square border-2 border-ink" style={{ gridTemplateColumns: tracks, gridTemplateRows: tracks }}>
        {visual.cells.flat().map((cell, index) => (
          <span key={index} className="grid place-items-center border border-edge bg-surface text-math">
            <MathText text={cell} />
          </span>
        ))}
      </div>
    </div>
  )
}

/** Shared SVG frame for the line drawings: scales to the sheet's width. */
function Frame({ width, height, children }: { width: number; height: number; children: ReactNode }) {
  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="block h-auto w-full max-w-md text-ink" focusable="false">
      {children}
    </svg>
  )
}

const LINE_WIDTH = 320
const LINE_PAD = 16

/** A number line with a tick for every integer, labels at the marks (and the ends), and jumps as arcs above it. */
function NumberLineDrawing({ visual }: { visual: NumberLine }) {
  const span = visual.max - visual.min
  const x = (value: number) => LINE_PAD + ((value - visual.min) / span) * (LINE_WIDTH - 2 * LINE_PAD)
  const y = 60
  const shown = new Map<number, string>([
    [visual.min, formatNumber(visual.min)],
    [visual.max, formatNumber(visual.max)],
  ])
  for (const mark of visual.marks) shown.set(mark.at, mark.label)
  return (
    <Frame width={LINE_WIDTH} height={90}>
      <line x1={LINE_PAD} x2={LINE_WIDTH - LINE_PAD} y1={y} y2={y} stroke="currentColor" strokeWidth={1.5} />
      {Array.from({ length: span + 1 }, (_, index) => visual.min + index).map((value) => (
        <line key={value} x1={x(value)} x2={x(value)} y1={y - 4} y2={y + 4} stroke="currentColor" strokeWidth={1} />
      ))}
      {visual.marks.map((mark) => (
        <circle key={mark.at} cx={x(mark.at)} cy={y} r={4} fill="currentColor" />
      ))}
      {[...shown].map(([at, text]) => (
        <text key={at} x={x(at)} y={y + 20} textAnchor="middle" fontSize={12} fill="currentColor">
          {text}
        </text>
      ))}
      {visual.hops.map((hop, index) => {
        const from = x(hop.from)
        const to = x(hop.to)
        const lift = Math.min(36, Math.abs(to - from) / 2 + 8)
        return (
          <path
            key={index}
            d={`M ${from} ${y - 6} Q ${(from + to) / 2} ${y - 6 - lift * 2} ${to} ${y - 6}`}
            fill="none"
            stroke="currentColor"
            strokeWidth={1.5}
            markerEnd="url(#visual-arrow)"
            className="animate-rise"
            style={{ animationDelay: `${index * 400}ms` }}
          />
        )
      })}
      <ArrowMarker />
    </Frame>
  )
}

/** Arrowhead for jumps. */
function ArrowMarker() {
  return (
    <defs>
      <marker id="visual-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 0 L 10 5 L 0 10 z" fill="currentColor" />
      </marker>
    </defs>
  )
}

/** A level balance: each side of the equation on its own pan, the beam over a fulcrum. */
function BalanceDrawing({ visual }: { visual: Balance }) {
  return (
    <div className="flex max-w-md flex-col items-stretch">
      <div className="grid grid-cols-2 gap-6 px-2">
        {[visual.left, visual.right].map((side, index) => (
          <span
            key={index}
            className="flex min-h-12 flex-wrap items-end justify-center gap-1 rounded-t-card border-2 border-b-0 border-edge bg-surface px-3 py-2 text-center text-math"
          >
            {typeof side === 'string' ? <MathText text={side} /> : <PanObjects boxes={side.boxes} marbles={side.marbles} />}
          </span>
        ))}
      </div>
      <Frame width={LINE_WIDTH} height={48}>
        <line x1={8} x2={LINE_WIDTH - 8} y1={6} y2={6} stroke="currentColor" strokeWidth={3} strokeLinecap="round" />
        <path d={`M ${LINE_WIDTH / 2} 8 L ${LINE_WIDTH / 2 - 18} 44 L ${LINE_WIDTH / 2 + 18} 44 Z`} fill="none" stroke="currentColor" strokeWidth={2} />
      </Frame>
    </div>
  )
}

/** Boxes (squares) and marbles (dots) on a pan, drawn as objects so no words are needed. */
function PanObjects({ boxes, marbles }: { boxes: number; marbles: number }) {
  return (
    <>
      {Array.from({ length: boxes }, (_, index) => (
        <span key={`b${index}`} className="size-6 rounded-chip border-2 border-ink bg-paper-deep" />
      ))}
      {Array.from({ length: marbles }, (_, index) => (
        <span key={`m${index}`} className="size-3.5 rounded-pill bg-ink" />
      ))}
    </>
  )
}

/** A term as a number (a true minus sign allowed), or null when it is not one. */
function termValue(term: string): number | null {
  const value = Number(term.replace('−', '-'))
  return term.trim() !== '' && Number.isFinite(value) ? value : null
}

/**
 * Terms on a line with an arc from each to the next, each labelled with the jump. Numeric terms sit at their value
 * (smaller to the left), so a falling sequence hops left; other terms are spaced evenly in order.
 */
function HopsDrawing({ visual }: { visual: SequenceHops }) {
  const count = visual.terms.length
  const values = visual.terms.map(termValue)
  const numeric = values.every((value): value is number => value !== null)
  const low = numeric ? Math.min(...values) : 0
  const high = numeric ? Math.max(...values) : 0
  const width = LINE_WIDTH - 2 * LINE_PAD - 24
  const x = (index: number) =>
    LINE_PAD + 12 + (numeric && high > low ? ((values[index] as number) - low) / (high - low) : index / (count - 1)) * width
  const y = 66
  return (
    <Frame width={LINE_WIDTH} height={92}>
      <line x1={LINE_PAD} x2={LINE_WIDTH - LINE_PAD} y1={y} y2={y} stroke="currentColor" strokeWidth={1} />
      {visual.terms.map((term, index) => (
        <g key={index}>
          <circle cx={x(index)} cy={y} r={4} fill="currentColor" />
          <text x={x(index)} y={y + 20} textAnchor="middle" fontSize={12} fill="currentColor">
            {term}
          </text>
        </g>
      ))}
      {visual.terms.slice(1).map((_, index) => {
        const from = x(index)
        const to = x(index + 1)
        const way = to >= from ? 1 : -1 // the arc leaves each dot on the side it travels to
        return (
          <g key={index} className="animate-rise" style={{ animationDelay: `${index * 400}ms` }}>
            <path
              d={`M ${from + 4 * way} ${y - 6} Q ${(from + to) / 2} ${y - 40} ${to - 4 * way} ${y - 6}`}
              fill="none"
              stroke="currentColor"
              strokeWidth={1.5}
              markerEnd="url(#visual-arrow)"
            />
            <text x={(from + to) / 2} y={y - 30} textAnchor="middle" fontSize={11} fill="currentColor">
              {visual.step}
            </text>
          </g>
        )
      })}
      <ArrowMarker />
    </Frame>
  )
}

/** Every outcome as a tile; a marked tile has a heavier border and a tick, with a legend saying what the tick means. */
function SampleSpaceDrawing({ visual }: { visual: SampleSpace }) {
  const t = useT()
  const marked = new Set(visual.marked)
  return (
    <div className="flex flex-col gap-2">
      <div className="grid w-fit gap-1.5" style={{ gridTemplateColumns: `repeat(${visual.columns}, minmax(2.75rem, auto))` }}>
        {visual.outcomes.map((outcome, index) => (
          <span
            key={index}
            className={`flex min-h-touch items-center justify-center gap-1 rounded-chip border bg-surface px-2 text-small ${marked.has(outcome) ? 'border-2 border-action font-semibold text-action' : 'border-line'}`}
          >
            {marked.has(outcome) && <TickIcon />}
            {outcome}
          </span>
        ))}
      </div>
      {marked.size > 0 && (
        <span className="flex items-center gap-1 text-tiny text-ink-muted">
          <TickIcon />
          {t('visual.markedLegend')}
        </span>
      )}
    </div>
  )
}

/** Each input squared, set against the target: "(−4)² = 16 ?". Nothing is worked out; that is the student's to do. */
function CompareSquaresDrawing({ visual }: { visual: CompareSquares }) {
  const target = formatNumber(visual.target)
  return (
    <div className="flex flex-wrap gap-2">
      {visual.inputs.map((input, index) => (
        <span key={index} className="flex min-w-16 flex-col items-center rounded-field border border-edge bg-surface px-3 py-2">
          <MathText text={input < 0 ? `(${formatNumber(input)})²` : `${input}²`} className="text-math" />
          <span className="text-small text-ink-muted">
            <MathText text={`= ${target} ?`} />
          </span>
        </span>
      ))}
    </div>
  )
}

/** Tick on a marked outcome. */
function TickIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" className="size-3.5 shrink-0" focusable="false">
      <path d="m5 12 5 5 9-10" />
    </svg>
  )
}
