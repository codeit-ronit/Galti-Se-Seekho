/**
 * App shell: the header (components/Header.tsx: logo, name and, on the upload screen, the language switch) above the
 * current screen, and the switch between screens.
 * Part of: UI. Talks to components/Header.tsx, screens/Upload.tsx, screens/Confirm.tsx, screens/Session.tsx and i18n.ts. Upload opens the
 * sample ("See a sample"), a live session from typed work, or, once photos are read, the confirm screen; confirming the
 * transcription opens the live session's Thinking Map. Leaving a live or photo session ends it, so the backend purges it.
 * The language chosen on the upload screen applies to every screen and is sent with each new session; it cannot change
 * mid-session, because the server words the cards in the session's language. The app opens in English every time
 * (owner's decision before the freeze, D47); the switch on the upload screen changes it, and nothing is remembered.
 */
import { useEffect, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import type { EvidenceConfirmation, Language, LiveSession, PhotoSession } from './api'
import Header from './components/Header'
import { HTML_LANG, LanguageContext } from './i18n'
import Confirm from './screens/Confirm'
import Session from './screens/Session'
import Upload from './screens/Upload'

/** The screen on show. Photos stay on this device: they are shown beside the transcription and in the notebook. */
type Screen =
  | { name: 'upload' }
  | { name: 'sample' }
  | { name: 'confirm'; session: PhotoSession; photos: File[] }
  | { name: 'live'; session: LiveSession; photos: File[] }

/** Page layout: a calm header, then the current screen. No router: plain state. */
export default function App() {
  const [screen, setScreen] = useState<Screen>({ name: 'upload' })
  const [language, setLanguage] = useState<Language>('english') // D47: always opens in English
  const continueRef = useRef<HTMLButtonElement>(null)
  const seeSampleRef = useRef<HTMLButtonElement>(null)

  // Screen readers and the browser's translate offer follow the chosen language.
  useEffect(() => {
    document.documentElement.lang = HTML_LANG[language]
  }, [language])

  /** Opens the session screen on sample data. */
  function openSample() {
    setScreen({ name: 'sample' })
    window.scrollTo(0, 0)
  }

  /** Opens the session screen on a live session (from typed work, or from confirmed photos). */
  function openLive(session: LiveSession, photos: File[] = []) {
    setScreen({ name: 'live', session, photos })
    window.scrollTo(0, 0)
  }

  /** Opens the confirm screen once the photos have been read. */
  function openConfirm(session: PhotoSession, photos: File[]) {
    setScreen({ name: 'confirm', session, photos })
    window.scrollTo(0, 0)
  }

  /** Confirms the transcription and opens its Thinking Map. Throws if it was not accepted, for Confirm to say so. */
  async function confirmPhotos(confirmation: EvidenceConfirmation) {
    if (screen.name !== 'confirm') return
    openLive(await screen.session.confirm(confirmation), screen.photos)
  }

  /** Returns to the upload screen with focus where the student left it. Leaving a session ends it. */
  function backToUpload() {
    const left = screen
    flushSync(() => setScreen({ name: 'upload' }))
    window.scrollTo(0, 0)
    if (left.name === 'live' || left.name === 'confirm') {
      // If this call fails, the backend still drops the session after 30 idle minutes.
      const end = left.name === 'live' ? left.session.client.end : left.session.end
      void end().catch(() => undefined)
      continueRef.current?.focus()
    } else {
      seeSampleRef.current?.focus()
    }
  }

  return (
    <LanguageContext value={language}>
      <div className="min-h-dvh">
        <Header onLanguageChange={screen.name === 'upload' ? setLanguage : undefined} />
        <main>
          {/* Hidden rather than unmounted, so photos and typed work are still there when the student comes back. */}
          <div hidden={screen.name !== 'upload'}>
            <Upload
              language={language}
              onStart={openLive}
              onRead={openConfirm}
              onSeeSample={openSample}
              continueRef={continueRef}
              seeSampleRef={seeSampleRef}
            />
          </div>
          {screen.name === 'sample' && <Session key="sample" onBack={backToUpload} live={null} />}
          {screen.name === 'confirm' && (
            <Confirm
              key={screen.session.reading.view.session_id}
              reading={screen.session.reading}
              photos={screen.photos}
              onConfirm={confirmPhotos}
              onBack={backToUpload}
            />
          )}
          {screen.name === 'live' && (
            <Session
              key={screen.session.view.session_id}
              onBack={backToUpload}
              live={screen.session}
              photos={screen.photos}
            />
          )}
        </main>
      </div>
    </LanguageContext>
  )
}
