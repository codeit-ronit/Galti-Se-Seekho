/**
 * Upload screen: the student adds one or two photos of the question and their working, or types both.
 * Part of: UI (perception entry). Talks to api.ts and i18n.ts; the language is chosen in the header
 * (components/Header.tsx) and sent with the new session. Layout (UI redesign A, notes/design/upload_reference.jpeg): the
 * tagline, a two-tone serif headline, a one-line lead and the amber photo tip on the left; the "Add your work" card on
 * the right (stacked on phones). The card switches between Photos (file rows, a drop zone that also takes dropped
 * photos, "Take a photo" on touch devices) and Type it out. With photos, "Check my working" uploads them for reading
 * and, once read, App.tsx opens the confirm screen; typed, it opens a live session from the question and working (one
 * step per line). While working, the card shows the real stages (sending, reading, checking), never a made-up
 * percentage. Every failure says what happened and offers a way on: try again, retake the photo, or type instead;
 * nothing waits forever (api.ts gives up after a fixed time). The development example ("See a sample") asks App.tsx to
 * open the sample session. JPEG and PNG only (D25). A next-day practice question saved in this browser
 * (screens/Card.tsx DuePractice) shows under the photo tip.
 */
import { useEffect, useId, useRef, useState, type DragEvent, type ReactNode, type Ref } from 'react'
import { flushSync } from 'react-dom'
import {
  MAX_LINE_TEXT,
  MAX_LINES,
  MAX_QUESTION_TEXT,
  PhotoRefusedError,
  RequestTimeoutError,
  startLiveSession,
  startPhotoSession,
  type Language,
  type LiveSession,
  type PhotoProblem,
  type PhotoSession,
  type UploadReply,
  type WorkStage,
} from '../api'
import { useT, type TextKey } from '../i18n'
import { DuePractice } from './Card'
import { photoTipNote } from './Confirm'

const MAX_PHOTOS = 2
const PHOTO_TYPES = ['image/jpeg', 'image/png'] // D25: JPEG and PNG only; the backend checks the bytes too

/** What to say when the backend refused a photo before reading it. */
const PROBLEM_TEXT: Record<PhotoProblem, TextKey> = {
  no_photos: 'problem.noPhotos',
  too_many: 'upload.maxPhotos',
  too_large: 'problem.tooLarge',
  not_supported: 'problem.notSupported',
  mismatch: 'problem.notSupported',
  corrupt: 'problem.corrupt',
  too_many_pixels: 'problem.tooManyPixels',
  too_small: 'problem.tooSmall',
}

/** The real stages of a Continue, in order. */
const PHOTO_STAGES: WorkStage[] = ['sending', 'reading']
const TYPED_STAGES: WorkStage[] = ['checking']
const STAGE_TEXT: Record<WorkStage, TextKey> = {
  sending: 'progress.sending',
  reading: 'progress.reading',
  checking: 'progress.checking',
}

/** Why the last Continue did not get through. Photo tips are kept raw, so they follow a change of language. */
type Failure =
  | { kind: 'refused'; problem: PhotoProblem }
  | { kind: 'not_maths' }
  | { kind: 'not_read'; photos: UploadReply['photos'] }
  | { kind: 'send_failed' }
  | { kind: 'timeout' }
  | { kind: 'check_failed' }

/** Failures where sending the same work again may succeed, so the main button becomes "Try again". */
const RETRYABLE = new Set<Failure['kind']>(['not_read', 'send_failed', 'timeout', 'check_failed'])

type Photo = { id: number; file: File }

/** How the work is added: photos, or typed out. */
type Mode = 'photos' | 'typed'
const MODES: { value: Mode; label: TextKey }[] = [
  { value: 'photos', label: 'upload.modePhotos' },
  { value: 'typed', label: 'upload.modeTyped' },
]

/** True for JPEG and PNG files; anything else is left out. */
function isImage(file: File): boolean {
  return PHOTO_TYPES.includes(file.type)
}

/** The typed working as lines: one step per line, blank lines left out. */
function linesOf(text: string): string[] {
  return text
    .split('\n')
    .map((line) => line.trim())
    .filter((line) => line !== '')
}

type UploadProps = {
  /** The language chosen in the header; the new session's help follows it. */
  language: Language
  /** Opens the session screen on a live session started from the typed work. */
  onStart: (session: LiveSession) => void
  /** Opens the confirm screen once the photos have been read. */
  onRead: (session: PhotoSession, photos: File[]) => void
  /** Opens the session screen on sample data. */
  onSeeSample: () => void
  /** Let App.tsx return focus to Continue or "See a sample" when the student comes back. */
  continueRef: Ref<HTMLButtonElement>
  seeSampleRef: Ref<HTMLButtonElement>
}

/** The upload screen: a headline and photo tip beside the "Add your work" card (photos or typed work, Check my working
 * with its progress, the privacy note and the development example). Stacked on phones, side by side on wide screens. */
export default function Upload({ language, onStart, onRead, onSeeSample, continueRef, seeSampleRef }: UploadProps) {
  const t = useT()
  const [photos, setPhotos] = useState<Photo[]>([])
  const [mode, setMode] = useState<Mode>('photos')
  const [typedQuestion, setTypedQuestion] = useState('')
  const [typedWorking, setTypedWorking] = useState('')
  const [pickNote, setPickNote] = useState<'only_images' | 'max_photos' | null>(null)
  const [stage, setStage] = useState<WorkStage | null>(null)
  const [failure, setFailure] = useState<Failure | null>(null)
  const [dragging, setDragging] = useState(false)
  const nextPhotoId = useRef(0)
  const choosePhotoInput = useRef<HTMLInputElement>(null)
  const newestReplaceInput = useRef<HTMLInputElement>(null)
  const questionField = useRef<HTMLTextAreaElement>(null)
  const modeName = useId()
  const typedQuestionId = useId()
  const typedWorkingId = useId()
  const noteId = useId()

  const question = typedQuestion.trim()
  const workingLines = linesOf(typedWorking)
  const tooLong = workingLines.length > MAX_LINES || workingLines.some((line) => line.length > MAX_LINE_TEXT)
  // The tab on show is what gets checked: photos, or the typed work. The other is kept for switching back.
  const usingPhotos = mode === 'photos'
  const ready = usingPhotos ? photos.length > 0 : question !== '' && workingLines.length > 0 && !tooLong
  const working = stage !== null

  /** What went wrong, in one or two short sentences. */
  function failureText(failed: Failure): string {
    switch (failed.kind) {
      case 'refused':
        return t(PROBLEM_TEXT[failed.problem], { max: MAX_PHOTOS })
      case 'not_maths':
        return t('error.notMaths')
      case 'not_read': {
        const tips = photoTipNote(failed.photos, t)
        return tips === '' ? t('error.notRead') : `${t('error.notRead')} ${tips}`
      }
      case 'send_failed':
        return t('error.sendFailed')
      case 'timeout':
        return t('error.timeout')
      case 'check_failed':
        return t('error.checkFailed')
    }
  }

  /** The one line under the button: the stage in progress, a failure, or what is still needed. Empty when ready. */
  function note(): string {
    if (stage !== null) return t(STAGE_TEXT[stage])
    if (failure !== null) return failureText(failure)
    if (!usingPhotos && tooLong) return t('upload.tooLong', { lines: MAX_LINES, chars: MAX_LINE_TEXT })
    if (ready) return ''
    return t('upload.needInput')
  }

  /** With photos: upload them for reading. Typed: open a live session from the typed work. */
  async function start() {
    if (!ready || working) return
    setFailure(null)
    setStage(usingPhotos ? 'sending' : 'checking')
    try {
      if (usingPhotos) await readPhotos()
      else onStart(await startLiveSession(language, question, workingLines))
    } catch (error) {
      if (error instanceof RequestTimeoutError) setFailure({ kind: 'timeout' })
      else if (!usingPhotos) setFailure({ kind: 'check_failed' })
      else if (error instanceof PhotoRefusedError) setFailure({ kind: 'refused', problem: error.problem })
      else setFailure({ kind: 'send_failed' })
    } finally {
      setStage(null)
    }
  }

  /** Uploads the photos. Read: on to the confirm screen. Not maths, or not read: say so, and end the session. */
  async function readPhotos() {
    const files = photos.map((photo) => photo.file)
    const session = await startPhotoSession(language, files, setStage)
    const { outcome } = session.reading
    if (outcome === 'read') {
      onRead(session, files)
      return
    }
    void session.end().catch(() => undefined) // nothing in it is needed any more
    setFailure(outcome === 'not_maths' ? { kind: 'not_maths' } : { kind: 'not_read', photos: session.reading.photos })
  }

  /** Switches between photos and typing. A failure belonged to the other tab, so it is cleared. */
  function chooseMode(next: Mode) {
    setMode(next)
    setFailure(null)
    setPickNote(null)
  }

  /** Clears the photos and opens the picker again, in the same tap. */
  function retake() {
    flushSync(() => {
      setPhotos([])
      setFailure(null)
      setPickNote(null)
    })
    choosePhotoInput.current?.focus()
    choosePhotoInput.current?.click()
  }

  /** Switches to typing, with focus in the question. The photos stay, in case the student switches back. */
  function typeInstead() {
    flushSync(() => chooseMode('typed'))
    questionField.current?.focus()
  }

  /** Add picked images up to the limit, and say why if any were left out. */
  function addPhotos(files: File[]) {
    const images = files.filter(isImage)
    const added = images
      .slice(0, MAX_PHOTOS - photos.length)
      .map((file) => ({ id: nextPhotoId.current++, file }))
    const next = [...photos, ...added]
    if (added.length > 0 && next.length === MAX_PHOTOS) {
      // At the limit the drop zone (holding the focused picker) disappears: render now, then focus the newest photo.
      flushSync(() => setPhotos(next))
      newestReplaceInput.current?.focus()
    } else {
      setPhotos(next)
    }
    if (added.length > 0) setFailure(null)
    if (images.length < files.length) setPickNote('only_images')
    else if (added.length < images.length) setPickNote('max_photos')
    else setPickNote(null)
  }

  /** Swap one photo for a newly picked image, keeping its place. */
  function replacePhoto(id: number, files: File[]) {
    const image = files.find(isImage)
    if (!image) {
      setPickNote(files.length > 0 ? 'only_images' : null)
      return
    }
    setPhotos(photos.map((photo) => (photo.id === id ? { id, file: image } : photo)))
    setPickNote(null)
    setFailure(null)
  }

  /** Remove one photo, then move focus to the drop zone's picker so keyboard users keep their place. */
  function removePhoto(id: number) {
    // Render synchronously so the picker exists before it receives focus.
    flushSync(() => setPhotos(photos.filter((photo) => photo.id !== id)))
    choosePhotoInput.current?.focus()
    setPickNote(null)
    setFailure(null)
  }

  /** Photos dropped on the drop zone are added like picked ones. */
  function dropPhotos(event: DragEvent<HTMLElement>) {
    event.preventDefault()
    setDragging(false)
    addPhotos(Array.from(event.dataTransfer.files))
  }

  return (
    <div className="mx-auto grid max-w-wide gap-stack px-gutter pt-8 pb-16 sm:pt-12 lg:grid-cols-[minmax(0,1fr)_minmax(0,30rem)] lg:gap-16 lg:pt-20">
      <div className="flex flex-col gap-6 lg:pt-10">
        <p className="text-small font-semibold text-action">{t('app.tagline')}</p>
        <h1 className="font-display text-display font-normal tracking-tight text-balance">
          <span className="block">{t('upload.titleLead')}</span>{' '}
          <span className="block text-action">{t('upload.titleRest')}</span>
        </h1>
        <p className="max-w-md text-ink-muted">{t('upload.lead')}</p>
        <p className="flex max-w-md items-start gap-3 rounded-field bg-turn-soft px-4 py-3 text-small text-turn-ink">
          <span className="mt-0.5">
            <TipIcon />
          </span>
          <span>{t('upload.photoTip')}</span>
        </p>
        <DuePractice />
      </div>

      <section aria-labelledby={`${modeName}-title`} className="flex flex-col gap-5 self-start rounded-card border border-line bg-surface p-card shadow-panel sm:p-7">
        <div className="flex flex-col gap-1">
          <h2 id={`${modeName}-title`} className="text-subtitle font-bold tracking-tight">
            {t('upload.cardTitle')}
          </h2>
          <p className="text-small text-ink-muted">{usingPhotos ? t('upload.cardLead') : t('upload.typedLead')}</p>
        </div>

        <fieldset>
          <legend className="sr-only">{t('upload.modeLegend')}</legend>
          <div className="segmented flex w-full">
            {MODES.map((option) => (
              <label key={option.value} className="flex-1">
                <input
                  type="radio"
                  name={modeName}
                  value={option.value}
                  checked={mode === option.value}
                  onChange={() => chooseMode(option.value)}
                  className="sr-only"
                />
                <span className="segment w-full">
                  {mode === option.value && <CheckIcon />}
                  {t(option.label)}
                </span>
              </label>
            ))}
          </div>
        </fieldset>

        {usingPhotos ? (
          <div className="flex flex-col gap-3">
            {photos.length > 0 && (
              <ul className="flex flex-col gap-3">
                {photos.map((photo, index) => (
                  <li key={photo.id} className="flex items-center gap-3 rounded-field border border-line bg-paper p-2">
                    <Thumbnail file={photo.file} alt={t('upload.photoAlt', { n: index + 1 })} />
                    <div className="flex min-w-0 flex-1 flex-col">
                      <p title={photo.file.name} className="truncate px-1 text-small font-semibold">
                        {photo.file.name}
                      </p>
                      <div className="-ml-2 flex flex-wrap">
                        <FilePicker
                          label={t('upload.replace')}
                          ariaLabel={t('upload.replaceNamed', { n: index + 1 })}
                          className="btn-ghost"
                          inputRef={index === photos.length - 1 ? newestReplaceInput : undefined}
                          onPick={(files) => replacePhoto(photo.id, files)}
                        />
                        <button
                          type="button"
                          aria-label={t('upload.removeNamed', { n: index + 1 })}
                          className="btn-ghost"
                          onClick={() => removePhoto(photo.id)}
                        >
                          {t('upload.remove')}
                        </button>
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            )}

            {photos.length < MAX_PHOTOS && (
              <>
                {/* The whole zone is the picker's label, so a click anywhere opens it; photos can be dropped on it too. */}
                <label
                  onDragOver={(event) => {
                    event.preventDefault()
                    setDragging(true)
                  }}
                  onDragLeave={(event) => {
                    if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false)
                  }}
                  onDrop={dropPhotos}
                  className={`flex cursor-pointer flex-col items-center gap-2 rounded-card border-2 border-dashed bg-action-soft px-card py-8 text-center transition-colors has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-action ${dragging ? 'border-action' : 'border-action/35 hover:border-action/70'}`}
                >
                  <input
                    ref={choosePhotoInput}
                    type="file"
                    accept={PHOTO_TYPES.join(',')}
                    multiple={MAX_PHOTOS - photos.length > 1}
                    className="sr-only"
                    onChange={(event) => {
                      addPhotos(Array.from(event.target.files ?? []))
                      event.target.value = '' // so the same file can be picked again later
                    }}
                  />
                  <span className="text-action">
                    <UpArrowIcon />
                  </span>
                  <span className="font-semibold text-action-strong">
                    {photos.length === 0 ? t('upload.choosePhotos') : t('upload.chooseOneMore')}
                  </span>
                  <span className="text-tiny text-ink-muted">{t('upload.photoLimits')}</span>
                </label>
                {/* Touch devices only: elsewhere the browser ignores the camera hint and this would open the same picker. */}
                <FilePicker
                  label={t('upload.takeAPhoto')}
                  camera
                  className="btn-ghost hidden self-center pointer-coarse:inline-flex"
                  onPick={addPhotos}
                />
              </>
            )}
            <p role="status" className="text-small empty:hidden">
              {pickNote === 'only_images' && t('upload.onlyImages')}
              {pickNote === 'max_photos' && t('upload.maxPhotos', { max: MAX_PHOTOS })}
            </p>
          </div>
        ) : (
          <div className="flex flex-col gap-5">
            <div className="flex flex-col gap-2">
              <label htmlFor={typedQuestionId} className="text-small font-medium">
                {t('common.question')}
              </label>
              <textarea
                ref={questionField}
                id={typedQuestionId}
                rows={2}
                value={typedQuestion}
                maxLength={MAX_QUESTION_TEXT}
                onChange={(event) => {
                  setTypedQuestion(event.target.value)
                  setFailure(null)
                }}
                className="field"
              />
            </div>
            <div className="flex flex-col gap-2">
              <label htmlFor={typedWorkingId} className="text-small font-medium">
                {t('upload.workingLabel')}
              </label>
              <textarea
                id={typedWorkingId}
                rows={5}
                value={typedWorking}
                // A generous cap on pasted text; the per-line limits are checked above.
                maxLength={MAX_LINES * (MAX_LINE_TEXT + 1)}
                spellCheck={false}
                autoCapitalize="off"
                autoCorrect="off"
                onChange={(event) => {
                  setTypedWorking(event.target.value)
                  setFailure(null)
                }}
                className="field"
              />
            </div>
          </div>
        )}

        <div className="flex flex-col gap-3">
          <button
            ref={continueRef}
            type="button"
            onClick={start}
            disabled={!ready}
            // While working, aria-disabled rather than disabled, so keyboard focus stays on the button.
            aria-disabled={working || undefined}
            aria-describedby={noteId}
            className="btn-primary w-full justify-between"
          >
            {failure !== null && RETRYABLE.has(failure.kind) ? t('action.retry') : t('confirm.check')}
            <ArrowIcon />
          </button>
          {stage !== null && <ProgressSteps stages={usingPhotos ? PHOTO_STAGES : TYPED_STAGES} current={stage} />}
          {/* Announces each stage and any failure; while working, the steps above show the same words. */}
          <p id={noteId} aria-live="polite" className={working ? 'sr-only' : 'text-center text-small text-ink-muted empty:hidden'}>
            {note()}
          </p>
          {failure !== null && usingPhotos && !working && (
            <div className="flex flex-wrap justify-center gap-2">
              <button type="button" onClick={retake} className="btn-quiet">
                <CameraIcon />
                {t('action.retake')}
              </button>
              <button type="button" onClick={typeInstead} className="btn-quiet">
                <KeyboardIcon />
                {t('action.typeInstead')}
              </button>
            </div>
          )}
        </div>

        <p className="flex items-start gap-2 border-t border-line pt-4 text-tiny text-ink-muted">
          <span className="mt-0.5">
            <InfoIcon />
          </span>
          <span>{t('upload.privacy')}</span>
        </p>

        {/* Uncontrolled, so it is still open when the student comes back from the sample and focus returns to it. */}
        <details className="group rounded-field border border-line">
          <summary className="flex min-h-touch cursor-pointer list-none items-center gap-2 rounded-field px-4 text-small font-semibold text-action [&::-webkit-details-marker]:hidden">
            <span className="transition-transform group-open:rotate-90">
              <DisclosureIcon />
            </span>
            {t('upload.devExample')}
          </summary>
          <div className="flex flex-col items-start gap-3 px-4 pt-1 pb-4">
            <p className="text-small text-ink-muted">{t('upload.devExampleNote')}</p>
            <button ref={seeSampleRef} type="button" onClick={onSeeSample} className="btn-secondary">
              {t('upload.seeSample')}
            </button>
          </div>
        </details>
      </section>
    </div>
  )
}

/** The stages of the work in progress: done ones ticked (neutral ink: a step finished, nothing about the maths), the current one turning. */
function ProgressSteps({ stages, current }: { stages: WorkStage[]; current: WorkStage }) {
  const t = useT()
  const at = stages.indexOf(current)
  return (
    // Visual only: the note under Continue announces the same words to screen readers.
    <ol aria-hidden="true" className="flex flex-col gap-2 rounded-card border border-line bg-surface px-card py-3">
      {stages.map((stage, index) => (
        <li key={stage} className={`flex items-center gap-2.5 text-small ${index > at ? 'text-ink-muted' : 'font-medium text-ink'}`}>
          {index < at ? <CheckIcon /> : index === at ? <Spinner /> : <span className="size-4 shrink-0 rounded-pill border-2 border-line" />}
          {t(STAGE_TEXT[stage])}
        </li>
      ))}
    </ol>
  )
}

/** A small turning ring for the current stage (static when reduced motion is preferred). */
function Spinner() {
  return <span className="size-4 shrink-0 animate-spin rounded-pill border-2 border-line border-t-action" />
}

type FilePickerProps = {
  label: string
  icon?: ReactNode
  className: string
  onPick: (files: File[]) => void
  ariaLabel?: string
  camera?: boolean
  multiple?: boolean
  inputRef?: Ref<HTMLInputElement>
}

/** A button-styled label around a visually hidden file input. Native, so it opens on every mobile browser. */
function FilePicker({ label, icon, className, onPick, ariaLabel, camera = false, multiple = false, inputRef }: FilePickerProps) {
  return (
    <label className={className}>
      <input
        ref={inputRef}
        type="file"
        accept={PHOTO_TYPES.join(',')}
        capture={camera ? 'environment' : undefined}
        multiple={multiple}
        aria-label={ariaLabel}
        className="sr-only"
        onChange={(event) => {
          onPick(Array.from(event.target.files ?? []))
          event.target.value = '' // so the same file can be picked again later
        }}
      />
      {icon}
      {label}
    </label>
  )
}

/** Small preview of one picked photo. Its temporary object URL is released when the photo changes or is removed. */
function Thumbnail({ file, alt }: { file: File; alt: string }) {
  const t = useT()
  const [url, setUrl] = useState<string>()
  const [failed, setFailed] = useState(false)

  // Created in an effect (not during render) so React's development double-mount cannot revoke a URL in use.
  useEffect(() => {
    const objectUrl = URL.createObjectURL(file)
    setUrl(objectUrl)
    setFailed(false)
    return () => URL.revokeObjectURL(objectUrl)
  }, [file])

  return (
    <div className="flex size-16 shrink-0 items-center justify-center overflow-hidden rounded-control border border-line bg-surface">
      {failed ? (
        // Some image types (e.g. HEIC outside Safari) cannot be shown; say so instead of a broken image.
        <p className="px-1 text-center text-tiny text-ink-muted">{t('upload.noPreview')}</p>
      ) : (
        url && <img src={url} alt={alt} onError={() => setFailed(true)} className="size-full object-cover" />
      )}
    </div>
  )
}

/** Shared frame for small decorative line icons. The text beside each icon carries the meaning. */
function Icon({ children, large = false }: { children: ReactNode; large?: boolean }) {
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
      className={`${large ? 'size-6' : 'size-4'} shrink-0`}
    >
      {children}
    </svg>
  )
}

/** Camera icon for taking a photo. */
function CameraIcon() {
  return (
    <Icon>
      <path d="M4 8h3l2-3h6l2 3h3v11H4z" />
      <circle cx="12" cy="13" r="3.5" />
    </Icon>
  )
}

/** Keyboard icon for typing the work instead. */
function KeyboardIcon() {
  return (
    <Icon>
      <rect x="2.5" y="6" width="19" height="12" rx="2" />
      <path d="M6.5 10h.01M10 10h.01M14 10h.01M17.5 10h.01M8 14h8" />
    </Icon>
  )
}

/** Tick for a finished stage. */
function CheckIcon() {
  return (
    <Icon>
      <path d="m5 12 5 5 9-10" />
    </Icon>
  )
}

/** Arrow at the end of the main button. */
function ArrowIcon() {
  return (
    <Icon>
      <path d="M5 12h14M13 6l6 6-6 6" />
    </Icon>
  )
}

/** Up arrow in the drop zone. */
function UpArrowIcon() {
  return (
    <Icon large>
      <path d="M12 19V5M6 11l6-6 6 6" />
    </Icon>
  )
}

/** A small framing ring beside the photo tip. */
function TipIcon() {
  return (
    <Icon>
      <circle cx="12" cy="12" r="8.5" />
      <circle cx="12" cy="12" r="4.5" />
    </Icon>
  )
}

/** Info mark beside the privacy note. */
function InfoIcon() {
  return (
    <Icon>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 11v5M12 8h.01" />
    </Icon>
  )
}

/** Solid triangle for the disclosure; it turns when the disclosure opens. */
function DisclosureIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false" className="size-3 shrink-0" fill="currentColor">
      <path d="M8 5v14l11-7z" />
    </svg>
  )
}
