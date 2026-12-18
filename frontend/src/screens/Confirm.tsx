/**
 * Confirm screen: the photo beside what was read from it, for the student to check before anything is checked.
 * Part of: UI (perception). Talks to api.ts (the reading and the confirmation body), components/MathInput.tsx and
 * i18n.ts; App.tsx sends the confirmation through the photo session and opens the Thinking Map.
 * Layout (UI redesign A): a serif headline, then one photo panel and one transcription card with labelled sections:
 * Question; Your working (lines in order, crossed-out lines struck through with a small tag); Rough work / margin.
 * One "Edit" button switches the card to edit mode, where every line shows its actions. Three kinds of change are
 * kept apart, each its own button with its own result:
 * - "That isn't what I wrote": a transcription correction. The evidence is updated; it earns nothing.
 * - "I just spotted a maths mistake": a repair. The written line stays as it is and a new version is added.
 * - "I can't read this": the line is kept and marked not checked.
 * Crossed-out and margin work stays. Symbols the reader was unsure of are underlined; a hard-to-read part must be kept
 * or changed before "Check my working"; nothing here hints at a mistake (spec 4.3). Desktop: photo on the left, kept
 * in view; phones: the photo on top, collapsible.
 * Also exports two pieces other screens reuse: PhotoImage (a picked photo) and photoTipNote (advice about photos).
 */
import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { flushSync } from 'react-dom'
import {
  MAX_LINE_TEXT,
  MAX_LINES,
  MAX_QUESTION_TEXT,
  RequestTimeoutError,
  SessionEndedError,
  type EvidenceConfirmation,
  type PhotoTip,
  type ReadLine,
  type UploadReply,
  type WrittenKind,
} from '../api'
import { MathInput, MathText } from '../components/MathInput'
import { useT, type TextKey, type Translate } from '../i18n'

/** How each kind of line is labelled. Main working has no badge. */
const KIND_LABEL: Record<WrittenKind, TextKey> = {
  main: 'kind.main',
  crossed_out: 'kind.crossed_out',
  margin: 'kind.margin',
  alternate: 'kind.alternate',
}
const KINDS: WrittenKind[] = ['main', 'crossed_out', 'margin', 'alternate']

const TIP_WORDS: Record<PhotoTip, TextKey> = {
  blurry: 'tip.blurry',
  dark: 'tip.dark',
  bright: 'tip.bright',
  small: 'tip.small',
}

/** Advice about the photos in one sentence per photo, or '' when there is none. Advice only: the photos were still read. */
export function photoTipNote(photos: UploadReply['photos'], t: Translate): string {
  return photos
    .filter((photo) => photo.tips.length > 0)
    .map((photo) => {
      const subject = photos.length > 1 ? t('tip.photoN', { n: photo.index + 1 }) : t('tip.thePhoto')
      return `${subject} ${photo.tips.map((tip) => t(TIP_WORDS[tip])).join(` ${t('tip.and')} `)}.`
    })
    .join(' ')
}

/** One line as the student is confirming it. */
type Row = {
  key: string
  /** The line as read; null for a line the student added. */
  read: ReadLine | null
  text: string
  kind: WrittenKind
  unreadable: boolean
  /** "I just spotted a maths mistake": the new version. The written text above is kept. */
  repair: string | null
  /** The student has looked at a hard-to-read line and kept or changed it. */
  checked: boolean
}

/** Which line's option is open (edit mode only), or the field for a missed line. */
type Panel = { key: string; mode: 'edit' | 'repair' } | { key: 'add'; mode: 'add' } | null

type ConfirmProps = {
  reading: UploadReply
  /** The photos as picked on this device, shown beside the transcription. Never sent back from the server. */
  photos: File[]
  /** Sends the confirmation; App.tsx opens the map. Throws if it was not accepted. */
  onConfirm: (confirmation: EvidenceConfirmation) => Promise<void>
  /** Back to the upload screen, to retake the photo or type the work. */
  onBack: () => void
}

/** The confirm screen: the photo panel beside the transcription card (question, working, rough work), an Edit mode for
 * changing what was read, and "Check my working". */
export default function Confirm({ reading, photos, onConfirm, onBack }: ConfirmProps) {
  const t = useT()
  const [questionId, setQuestionId] = useState<string | null>(reading.questions[0]?.id ?? null)
  const [questionText, setQuestionText] = useState(reading.questions[0]?.text ?? '')
  const [questionChecked, setQuestionChecked] = useState(false)
  const [editingQuestion, setEditingQuestion] = useState(() => (reading.questions[0]?.text ?? '') === '')
  const [rows, setRows] = useState<Row[]>(() =>
    reading.lines.map((line) => ({
      key: line.id,
      read: line,
      text: line.text,
      kind: line.kind,
      unreadable: false,
      repair: null,
      checked: false,
    })),
  )
  const [editing, setEditing] = useState(false)
  const [panel, setPanel] = useState<Panel>(null)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<'failed' | 'timeout' | null>(null)
  const [ended, setEnded] = useState(false)
  const [photoOpen, setPhotoOpen] = useState(true)
  const headingRef = useRef<HTMLHeadingElement>(null)
  const changeQuestionRef = useRef<HTMLButtonElement>(null)
  const nextAdded = useRef(1)
  const baseId = useId()
  const photoId = `${baseId}-photo`
  const questionHeadingId = `${baseId}-question`
  const noteId = `${baseId}-note`

  useEffect(() => headingRef.current?.focus(), [])

  const question = reading.questions.find((candidate) => candidate.id === questionId) ?? null
  // With several questions on the page, only the chosen one's lines are shown (and lines the reader could not place).
  const shown = rows.filter((row) => row.read === null || questionId === null || row.read.question === null || row.read.question === questionId)
  const working = shown.filter((row) => row.kind !== 'margin')
  const rough = shown.filter((row) => row.kind === 'margin')
  const toCheck = shown.filter((row) => row.read?.critical && !row.checked && !row.unreadable).length
  const questionToCheck = question?.critical === true && !questionChecked
  const typedQuestion = questionText.trim()
  const ready = typedQuestion !== '' && shown.length > 0 && shown.length <= MAX_LINES && toCheck === 0 && !questionToCheck
  const tips = photoTipNote(reading.photos, t)

  /** The id of a line's first action in edit mode, so "Change it" can put focus there. */
  function firstActionId(key: string): string {
    return `${baseId}-line-${key}`
  }

  /** Changes one line. */
  function update(key: string, change: Partial<Row>) {
    setRows((current) => current.map((row) => (row.key === key ? { ...row, ...change } : row)))
  }

  /** Picks the question to work on, with its text as read. */
  function chooseQuestion(id: string) {
    const chosen = reading.questions.find((candidate) => candidate.id === id)
    setQuestionId(id)
    setQuestionText(chosen?.text ?? '')
    setQuestionChecked(false)
    setEditingQuestion((chosen?.text ?? '') === '')
    setPanel(null)
  }

  /** Edit on, or Done. Done closes any open option; a question that was never read keeps its field. */
  function toggleEditing() {
    if (editing) {
      setPanel(null)
      if (questionText.trim() !== '') setEditingQuestion(false)
    }
    setEditing(!editing)
  }

  /** "Change it" beside a hard-to-read line: edit mode, with focus on that line's first action. */
  function changeLine(key: string) {
    flushSync(() => setEditing(true))
    document.getElementById(firstActionId(key))?.focus()
  }

  /** "Change it" beside a hard-to-read question: edit mode with the question's field open (it takes focus). */
  function changeQuestion() {
    setEditing(true)
    setEditingQuestion(true)
  }

  /** Closes the question's field and returns focus to its Change button. */
  function closeQuestionEditor() {
    flushSync(() => setEditingQuestion(false))
    changeQuestionRef.current?.focus()
  }

  /** Sends the confirmation: each shown line with where it came from and what the student did to it. */
  async function confirm() {
    if (!ready || busy) return
    setBusy(true)
    setFailure(null)
    const confirmation: EvidenceConfirmation = {
      question: typedQuestion,
      question_source: questionId,
      lines: shown.map((row) => ({
        source: row.read?.id ?? null,
        text: row.text,
        kind: row.kind,
        unreadable: row.unreadable,
        repair: row.unreadable ? null : row.repair,
      })),
    }
    try {
      await onConfirm(confirmation)
    } catch (error) {
      if (error instanceof SessionEndedError) setEnded(true)
      else setFailure(error instanceof RequestTimeoutError ? 'timeout' : 'failed')
    } finally {
      setBusy(false)
    }
  }

  /** The one line under "Check my working": progress, a failure, or what is still needed. */
  function note(): string {
    if (busy) return t('progress.checking')
    if (failure === 'timeout') return t('error.timeout')
    if (failure === 'failed') return t('error.checkFailed')
    if (questionToCheck || toCheck > 0) return t('confirm.checkHardFirst')
    if (typedQuestion === '') return t('confirm.typeQuestion')
    if (shown.length === 0) return t('confirm.addOneLine')
    if (shown.length > MAX_LINES) return t('confirm.maxLines', { max: MAX_LINES })
    return ''
  }

  /** One line of the transcription. Lines are numbered down the card: working first, then rough work. */
  function lineItem(row: Row, number: number) {
    return (
      <LineItem
        key={row.key}
        row={row}
        number={number}
        editing={editing}
        firstActionId={firstActionId(row.key)}
        panel={panel !== null && panel.mode !== 'add' && panel.key === row.key ? panel.mode : null}
        onOpen={(mode) => setPanel({ key: row.key, mode })}
        onClose={() => setPanel(null)}
        onChange={(change) => update(row.key, change)}
        onChangeIt={() => changeLine(row.key)}
        onRemove={() => {
          setRows((current) => current.filter((candidate) => candidate.key !== row.key))
          setPanel(null)
        }}
      />
    )
  }

  if (ended) {
    return (
      <div className="mx-auto flex max-w-narrow flex-col items-start gap-4 px-gutter pt-10">
        <h1 ref={headingRef} tabIndex={-1} className="font-display text-title font-semibold tracking-tight outline-none">
          {t('ended.title')}
        </h1>
        <button type="button" onClick={onBack} className="btn-secondary">
          {t('action.startAgain')}
        </button>
      </div>
    )
  }

  return (
    <div className="mx-auto max-w-wide px-gutter pb-16">
      <div className="py-4">
        <button type="button" onClick={onBack} className="btn-quiet">
          <BackIcon />
          {t('action.retake')}
        </button>
      </div>
      <h1 ref={headingRef} tabIndex={-1} className="font-display text-title font-semibold tracking-tight text-balance outline-none">
        {t('confirm.title')}
      </h1>
      <p className="mt-2 text-ink-muted">{t('confirm.subtitle')}</p>

      <div
        className={`mt-8 grid items-start gap-6 lg:gap-8 ${photos.length > 0 ? 'lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]' : 'max-w-narrow'}`}
      >
        {photos.length > 0 && (
          <section
            aria-labelledby={`${photoId}-title`}
            className="flex flex-col gap-3 rounded-card border border-line bg-surface p-card shadow-card lg:sticky lg:top-6"
          >
            <div className="flex items-center justify-between gap-3">
              <h2 id={`${photoId}-title`} className="text-heading font-semibold">
                {t('confirm.photoRegion')}
              </h2>
              {/* Phones only: the photo can be folded away to give the lines room. Desktop always shows it. */}
              <button
                type="button"
                aria-expanded={photoOpen}
                aria-controls={photoId}
                onClick={() => setPhotoOpen((open) => !open)}
                className="btn-ghost lg:hidden"
              >
                <ImageIcon />
                {photoOpen ? t('confirm.hidePhoto') : t('confirm.showPhoto')}
              </button>
            </div>
            <div id={photoId} className={photoOpen ? 'flex flex-col gap-3' : 'hidden lg:flex lg:flex-col lg:gap-3'}>
              {photos.map((photo, index) => (
                <PhotoImage key={index} file={photo} alt={t('confirm.photoAlt', { n: index + 1 })} />
              ))}
              {tips !== '' && (
                <p className="flex items-start gap-2 rounded-field bg-turn-soft px-3 py-2 text-small text-turn-ink">
                  <span className="mt-0.5">
                    <TipIcon />
                  </span>
                  <span>
                    {tips} {t('confirm.retakeHint')}
                  </span>
                </p>
              )}
            </div>
          </section>
        )}

        <section
          aria-labelledby={`${baseId}-read`}
          className="flex flex-col gap-6 rounded-card border border-line bg-surface p-card shadow-panel sm:p-7"
        >
          <div className="flex flex-col gap-1">
            <div className="flex items-center justify-between gap-3">
              <h2 id={`${baseId}-read`} className="text-subtitle font-bold tracking-tight">
                {t('confirm.readRegion')}
              </h2>
              <button type="button" onClick={toggleEditing} className={editing ? 'btn-secondary' : 'btn-quiet'}>
                {editing ? <CheckIcon /> : <PencilIcon />}
                {editing ? t('confirm.done') : t('confirm.edit')}
              </button>
            </div>
            {editing && <p className="text-small text-ink-muted">{t('confirm.editing')}</p>}
          </div>

          {reading.questions.length > 1 && (
            <QuestionChoice questions={reading.questions} value={questionId} onChange={chooseQuestion} />
          )}

          <div className="flex flex-col gap-2">
            <SectionTitle id={questionHeadingId}>{t('common.question')}</SectionTitle>
            {editingQuestion ? (
              <QuestionEditor
                key={questionId ?? 'typed'} // a different question starts from its own text
                labelledBy={questionHeadingId}
                initial={questionText}
                canCancel={questionText.trim() !== ''}
                onSave={(text) => {
                  setQuestionText(text)
                  setQuestionChecked(true)
                  closeQuestionEditor()
                }}
                onCancel={closeQuestionEditor}
              />
            ) : (
              <div className="flex items-start gap-3">
                <span className="min-w-0 flex-1 overflow-x-auto py-1.5 text-math">
                  <MathText text={questionText} />
                </span>
                {editing && (
                  <button
                    ref={changeQuestionRef}
                    type="button"
                    aria-label={t('confirm.changeQuestion')}
                    onClick={() => setEditingQuestion(true)}
                    className="btn-quiet"
                  >
                    <PencilIcon />
                    {t('confirm.change')}
                  </button>
                )}
              </div>
            )}
            {question && question.unclear.length > 0 && (
              <p className="text-small text-ink-muted">
                {t('confirm.notSure')} <Unsure symbols={question.unclear} />
              </p>
            )}
            {questionToCheck && (
              <HardToRead
                onKeep={() => setQuestionChecked(true)}
                keepLabel={t('confirm.questionRight')}
                onChange={editing || editingQuestion ? undefined : changeQuestion}
                changeWhat={t('common.question')}
              />
            )}
          </div>

          <div className="flex flex-col gap-2 border-t border-line pt-5">
            <SectionTitle>{t('confirm.working')}</SectionTitle>
            {shown.some((row) => (row.read?.unclear.length ?? 0) > 0) && (
              <p className="text-small text-ink-muted">
                <span className="underline decoration-dotted decoration-2 underline-offset-4">{t('confirm.dotted')}</span>:{' '}
                {t('confirm.dottedMeans')}
              </p>
            )}
            <ol className={`flex flex-col ${editing ? 'gap-3' : 'divide-y divide-line'}`}>
              {working.map((row, index) => lineItem(row, index + 1))}
            </ol>
          </div>

          {rough.length > 0 && (
            <div className="flex flex-col gap-2 border-t border-line pt-5">
              <SectionTitle>{t('confirm.rough')}</SectionTitle>
              <ol className={`flex flex-col ${editing ? 'gap-3' : 'divide-y divide-line'}`}>
                {rough.map((row, index) => lineItem(row, working.length + index + 1))}
              </ol>
            </div>
          )}

          {(editing || shown.length === 0) &&
            (panel?.mode === 'add' ? (
              <div className="rounded-field border border-line p-4">
                <MathInput
                  label={t('confirm.missedLine')}
                  submitLabel={t('common.add')}
                  busy={false}
                  autoFocus
                  onSubmit={async (text) => {
                    const key = `added-${nextAdded.current++}`
                    setRows((current) => [
                      ...current,
                      { key, read: null, text, kind: 'main', unreadable: false, repair: null, checked: true },
                    ])
                    setPanel(null)
                    return true
                  }}
                />
                <button type="button" onClick={() => setPanel(null)} className="btn-quiet mt-3">
                  {t('common.cancel')}
                </button>
              </div>
            ) : (
              <button type="button" onClick={() => setPanel({ key: 'add', mode: 'add' })} className="btn-quiet self-start">
                <PlusIcon />
                {t('confirm.addLine')}
              </button>
            ))}

          <div className="flex flex-col gap-2 border-t border-line pt-5">
            <button
              type="button"
              onClick={confirm}
              disabled={!ready}
              aria-disabled={busy || undefined}
              aria-describedby={noteId}
              className="btn-primary w-full justify-between"
            >
              {failure !== null ? t('action.retry') : t('confirm.check')}
              <ArrowIcon />
            </button>
            <p id={noteId} aria-live="polite" className="flex items-center justify-center gap-2 text-center text-small text-ink-muted empty:hidden">
              {busy && <Spinner />}
              {note()}
            </p>
          </div>
        </section>
      </div>
    </div>
  )
}

/** A small section label inside the transcription card. */
function SectionTitle({ id, children }: { id?: string; children: ReactNode }) {
  return (
    <h3 id={id} className="text-small font-semibold text-ink-muted">
      {children}
    </h3>
  )
}

type QuestionEditorProps = {
  labelledBy: string
  initial: string
  canCancel: boolean
  onSave: (text: string) => void
  onCancel: () => void
}

/** The question as a text field, for when it was read wrong or not found. */
function QuestionEditor({ labelledBy, initial, canCancel, onSave, onCancel }: QuestionEditorProps) {
  const t = useT()
  const [text, setText] = useState(initial)
  const trimmed = text.trim()
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        if (trimmed !== '') onSave(trimmed)
      }}
      className="flex flex-col gap-2"
    >
      <textarea
        aria-labelledby={labelledBy}
        rows={2}
        value={text}
        maxLength={MAX_QUESTION_TEXT}
        autoFocus={canCancel} // opened by "Change"; a question that was never read waits without grabbing focus
        onChange={(event) => setText(event.target.value)}
        className="field"
      />
      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={trimmed === ''} className="btn-primary">
          {t('common.save')}
        </button>
        {canCancel && (
          <button type="button" onClick={onCancel} className="btn-quiet">
            {t('common.cancel')}
          </button>
        )}
      </div>
    </form>
  )
}

type LineItemProps = {
  row: Row
  number: number
  /** Edit mode: the line's three actions show. */
  editing: boolean
  /** The id of the first action, for focus. */
  firstActionId: string
  panel: 'edit' | 'repair' | null
  onOpen: (mode: 'edit' | 'repair') => void
  onClose: () => void
  onChange: (change: Partial<Row>) => void
  /** "Change it" beside a hard-to-read line (outside edit mode). */
  onChangeIt: () => void
  onRemove: () => void
}

/** One line: as read (unsure symbols underlined, crossed-out work struck with a tag), anything the student did to it,
 * and, in edit mode, its three separate actions. */
function LineItem({ row, number, editing, firstActionId, panel, onOpen, onClose, onChange, onChangeIt, onRemove }: LineItemProps) {
  const t = useT()
  const read = row.read
  const unclear = read !== null && row.text === read.text ? read.unclear : []
  const needsCheck = read?.critical === true && !row.checked && !row.unreadable
  const firstActionRef = useRef<HTMLButtonElement>(null)

  /** Closes the open option and returns focus to this line's first action. */
  function close() {
    flushSync(onClose)
    firstActionRef.current?.focus()
  }

  return (
    <li className={editing ? 'rounded-field border border-line px-3 py-2' : 'py-2'}>
      <div className="flex items-start gap-3">
        <span aria-hidden="true" className="w-5 shrink-0 pt-2.5 text-right text-tiny text-ink-muted tabular-nums">
          {number}
        </span>
        <div className="flex min-w-0 flex-1 flex-col gap-1 py-1">
          <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
            <LineText text={row.text} unclear={unclear} struck={row.kind === 'crossed_out'} />
            {row.kind !== 'main' && row.kind !== 'margin' && <KindBadge kind={row.kind} />}
          </div>
          {row.unreadable && (
            <p className="flex items-center gap-1.5 text-small text-carried">
              <DashIcon />
              {t('confirm.unreadable')}
            </p>
          )}
          {row.repair !== null && !row.unreadable && (
            <div className="mt-1 border-l-2 border-action/40 pl-3">
              <p className="text-small text-ink-muted">{t('confirm.newVersion')}</p>
              <MathText text={row.repair} block className="text-math" />
            </div>
          )}
          {needsCheck && panel === null && (
            <HardToRead
              onKeep={() => onChange({ checked: true })}
              keepLabel={t('confirm.itsRight')}
              onChange={editing ? undefined : onChangeIt}
              changeWhat={t('confirm.lineN', { n: number })}
            />
          )}

          {editing && panel === null && (
            // The three changes stay separate buttons, each with its own result (spec 4.3).
            <div role="group" aria-label={t('confirm.lineN', { n: number })} className="mt-2 flex flex-wrap gap-2">
              <button ref={firstActionRef} id={firstActionId} type="button" onClick={() => onOpen('edit')} className="btn-quiet px-3">
                <PencilIcon />
                {t('confirm.notWritten')}
              </button>
              {read !== null && (
                <button type="button" onClick={() => onOpen('repair')} className="btn-quiet px-3">
                  <NewVersionIcon />
                  {t('confirm.spotted')}
                </button>
              )}
              <button
                type="button"
                onClick={() => onChange({ unreadable: true, repair: null, checked: true })}
                className="btn-quiet px-3"
              >
                <EyeOffIcon />
                {t('confirm.cantRead')}
              </button>
              {(row.unreadable || row.repair !== null) && (
                <button type="button" onClick={() => onChange({ unreadable: false, repair: null })} className="btn-ghost">
                  {t('common.undo')}
                </button>
              )}
            </div>
          )}

          {panel === 'edit' && (
            <div className="mt-3 flex flex-col gap-4 border-t border-line pt-3">
              <MathInput
                label={t('confirm.whatIWrote')}
                submitLabel={t('common.save')}
                busy={false}
                initialValue={row.text}
                autoFocus
                onSubmit={async (text) => {
                  onChange({ text: text.slice(0, MAX_LINE_TEXT), unreadable: false, checked: true })
                  close()
                  return true
                }}
              />
              <KindChoice value={row.kind} onChange={(kind) => onChange({ kind, checked: true })} />
              <div className="flex flex-wrap gap-2">
                <button type="button" onClick={onRemove} className="btn-quiet">
                  <RemoveIcon />
                  {t('confirm.removeLine')}
                </button>
                <button type="button" onClick={close} className="btn-quiet">
                  {t('common.cancel')}
                </button>
              </div>
            </div>
          )}

          {panel === 'repair' && (
            <div className="mt-3 flex flex-col gap-3 border-t border-line pt-3">
              <p className="text-small text-ink-muted">{t('confirm.repairNote')}</p>
              <MathInput
                label={t('confirm.newVersion')}
                submitLabel={t('common.add')}
                busy={false}
                initialValue={row.repair ?? row.text}
                autoFocus
                onSubmit={async (text) => {
                  if (text === row.text) return false // the same line is not a new version
                  onChange({ repair: text, unreadable: false, checked: true })
                  close()
                  return true
                }}
              />
              <button type="button" onClick={close} className="btn-quiet self-start">
                {t('common.cancel')}
              </button>
            </div>
          )}
        </div>
      </div>
    </li>
  )
}

type HardToReadProps = {
  onKeep: () => void
  keepLabel: string
  /** Outside edit mode: "Change it" opens edit mode at this part. In edit mode the actions are already there. */
  onChange?: () => void
  /** Which part "Change it" changes, for screen readers ("Line 3", "Question"); the visible words stay "Change it". */
  changeWhat: string
}

/** A hard-to-read part: keep it as read, or change it. Until one is chosen, "Check my working" waits. */
function HardToRead({ onKeep, keepLabel, onChange, changeWhat }: HardToReadProps) {
  const t = useT()
  return (
    <div className="mt-2 flex flex-wrap items-center gap-2">
      <p className="flex items-center gap-1.5 text-small font-medium text-ink">
        <QuestionIcon />
        {t('confirm.hardToRead')}
      </p>
      <button type="button" onClick={onKeep} className="btn-quiet">
        <CheckIcon />
        {keepLabel}
      </button>
      {onChange && (
        <button type="button" onClick={onChange} className="btn-quiet">
          <PencilIcon />
          {t('confirm.changeIt')}
          <span className="sr-only"> ({changeWhat})</span>
        </button>
      )}
    </div>
  )
}

/** A line of maths with the symbols the reader was unsure of underlined; struck through if it was crossed out. */
function LineText({ text, unclear, struck }: { text: string; unclear: string[]; struck: boolean }) {
  const t = useT()
  const parts = splitUnclear(text, unclear)
  return (
    <span className={`relative block w-fit max-w-full overflow-x-auto text-math ${struck ? 'text-ink-muted' : ''}`}>
      <span className="whitespace-nowrap">
        {parts.map((part, index) =>
          part.unsure ? (
            <mark key={index} className="rounded-chip bg-line/60 text-inherit underline decoration-dotted decoration-2 underline-offset-4">
              <span className="sr-only">{t('confirm.notSureSr')} </span>
              {part.text}
            </mark>
          ) : (
            <MathText key={index} text={part.text} />
          ),
        )}
      </span>
      {/* Drawn, because CSS line-through does not reach into KaTeX's boxes. */}
      {struck && <span aria-hidden="true" className="pointer-events-none absolute inset-x-0 top-1/2 border-t-2 border-ink-muted" />}
    </span>
  )
}

/** The text in runs, with every occurrence of an unsure symbol marked. */
function splitUnclear(text: string, unclear: string[]): { text: string; unsure: boolean }[] {
  const marked = new Array<boolean>(text.length).fill(false)
  for (const symbol of unclear) {
    if (symbol === '') continue
    for (let at = text.indexOf(symbol); at !== -1; at = text.indexOf(symbol, at + symbol.length)) {
      marked.fill(true, at, at + symbol.length)
    }
  }
  const parts: { text: string; unsure: boolean }[] = []
  for (let index = 0; index < text.length; index++) {
    const last = parts.at(-1)
    if (last && last.unsure === marked[index]) last.text += text[index]
    else parts.push({ text: text[index], unsure: marked[index] })
  }
  return parts
}

/** The symbols the reader was unsure of, for a sentence. */
function Unsure({ symbols }: { symbols: string[] }) {
  return (
    <>
      {symbols.map((symbol, index) => (
        <span key={index}>
          {index > 0 && ', '}
          <mark className="rounded-chip bg-line/60 px-0.5 text-inherit underline decoration-dotted decoration-2 underline-offset-4">
            {symbol}
          </mark>
        </span>
      ))}
    </>
  )
}

/** The kind of a line that is not main working, with an icon so it never relies on colour. */
function KindBadge({ kind }: { kind: WrittenKind }) {
  const t = useT()
  return (
    <span className="chip">
      {kind === 'crossed_out' ? <StrikeIcon /> : <SideIcon />}
      {t(KIND_LABEL[kind])}
    </span>
  )
}

/** Where the line sits on the page; changing it is a transcription correction. */
function KindChoice({ value, onChange }: { value: WrittenKind; onChange: (kind: WrittenKind) => void }) {
  const t = useT()
  const name = useId()
  return (
    <fieldset>
      <legend className="text-small font-medium">{t('confirm.kindLegend')}</legend>
      <div className="mt-2 flex flex-wrap gap-2">
        {KINDS.map((kind) => (
          <label key={kind}>
            <input
              type="radio"
              name={name}
              value={kind}
              checked={value === kind}
              onChange={() => onChange(kind)}
              className="sr-only"
            />
            <span className="choice">
              {value === kind && <CheckIcon />}
              {t(KIND_LABEL[kind])}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  )
}

type QuestionChoiceProps = { questions: UploadReply['questions']; value: string | null; onChange: (id: string) => void }

/** Several questions on the page: the student picks the one to work on. */
function QuestionChoice({ questions, value, onChange }: QuestionChoiceProps) {
  const t = useT()
  const name = useId()
  return (
    <fieldset>
      <legend className="text-small font-medium text-ink-muted">{t('confirm.whichQuestion')}</legend>
      <div className="mt-2 flex flex-col gap-2">
        {questions.map((question) => (
          <label key={question.id}>
            <input
              type="radio"
              name={name}
              value={question.id}
              checked={value === question.id}
              onChange={() => onChange(question.id)}
              className="sr-only"
            />
            <span className="choice w-full justify-start rounded-field py-2 text-body font-normal">
              {value === question.id ? <CheckIcon /> : <span className="size-4 shrink-0" />}
              <MathText text={question.text} />
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  )
}

/** A picked photo, shown whole. Its temporary object URL is released when it changes or leaves the screen. */
export function PhotoImage({ file, alt }: { file: File; alt: string }) {
  const [url, setUrl] = useState<string>()
  useEffect(() => {
    const objectUrl = URL.createObjectURL(file)
    setUrl(objectUrl)
    return () => URL.revokeObjectURL(objectUrl)
  }, [file])
  return (
    <div className="overflow-hidden rounded-field border border-line bg-paper">
      {url && <img src={url} alt={alt} className="max-h-[60vh] w-full object-contain lg:max-h-[80vh]" />}
    </div>
  )
}

/** A small turning ring for work in progress (static when reduced motion is preferred); words go beside it. */
function Spinner() {
  return <span aria-hidden="true" className="size-4 shrink-0 animate-spin rounded-pill border-2 border-line border-t-action" />
}

// Icons: decorative; the words beside each one carry the meaning.

/** Shared frame for the icons below. */
function Icon({ children }: { children: ReactNode }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.75}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      className="size-4 shrink-0"
    >
      {children}
    </svg>
  )
}

/** Left arrow for going back. */
function BackIcon() {
  return (
    <Icon>
      <path d="M19 12H5" />
      <path d="m11 6-6 6 6 6" />
    </Icon>
  )
}

/** Picture, for showing or hiding the photo. */
function ImageIcon() {
  return (
    <Icon>
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <circle cx="9" cy="10" r="1.5" />
      <path d="m21 16-5-5-9 9" />
    </Icon>
  )
}

/** Pencil, for changing what was read. */
function PencilIcon() {
  return (
    <Icon>
      <path d="M4 20h4L19 9l-4-4L4 16z" />
      <path d="m13.5 6.5 4 4" />
    </Icon>
  )
}

/** A page with a new line, for a new version of a line (the written one stays). */
function NewVersionIcon() {
  return (
    <Icon>
      <rect x="4" y="3" width="12" height="15" rx="1.5" />
      <path d="M8 8h4M8 12h2" />
      <path d="M19 14v6M16 17h6" />
    </Icon>
  )
}

/** Crossed-out eye, for a line that can't be read. */
function EyeOffIcon() {
  return (
    <Icon>
      <path d="M3 12s3.5-6 9-6c1.6 0 3 .5 4.2 1.2M21 12s-3.5 6-9 6c-1.6 0-3-.5-4.2-1.2" />
      <path d="M4 4l16 16" />
    </Icon>
  )
}

/** Struck text, for crossed-out work. */
function StrikeIcon() {
  return (
    <Icon>
      <path d="M4 12h16" />
      <path d="M8 6h8M8 18h8" />
    </Icon>
  )
}

/** A note at the side, for margin work and other tries. */
function SideIcon() {
  return (
    <Icon>
      <rect x="3" y="4" width="12" height="16" rx="1.5" />
      <path d="M19 8v8" />
    </Icon>
  )
}

/** Question mark, for a hard-to-read part. */
function QuestionIcon() {
  return (
    <Icon>
      <circle cx="12" cy="12" r="9" />
      <path d="M9.5 9.5a2.5 2.5 0 0 1 4.6 1.3c0 1.7-2.1 2-2.1 3.4" />
      <path d="M12 17.5h.01" />
    </Icon>
  )
}

/** Dash, for a line that will not be checked. */
function DashIcon() {
  return (
    <Icon>
      <circle cx="12" cy="12" r="9" strokeDasharray="3 3" />
      <path d="M8 12h8" />
    </Icon>
  )
}

/** Plus, for adding a line. */
function PlusIcon() {
  return (
    <Icon>
      <path d="M12 5v14M5 12h14" />
    </Icon>
  )
}

/** Cross, for removing a line. */
function RemoveIcon() {
  return (
    <Icon>
      <path d="M6 6l12 12M18 6 6 18" />
    </Icon>
  )
}

/** Tick, for keeping a reading or a chosen option. */
function CheckIcon() {
  return (
    <Icon>
      <path d="m5 12 5 5 9-10" />
    </Icon>
  )
}

/** Arrow at the end of "Check my working". */
function ArrowIcon() {
  return (
    <Icon>
      <path d="M5 12h14M13 6l6 6-6 6" />
    </Icon>
  )
}

/** A small framing ring beside advice about the photo. */
function TipIcon() {
  return (
    <Icon>
      <circle cx="12" cy="12" r="8.5" />
      <circle cx="12" cy="12" r="4.5" />
    </Icon>
  )
}
