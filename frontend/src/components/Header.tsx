/**
 * The header on every page: the logo tile and the "Galti Se Seekho" wordmark on the left; on the upload page the
 * Hinglish/English switch on the right, elsewhere the chosen language shown without a switch (the language cannot
 * change mid-session, because the server words the cards in the session's language). A thin border underneath.
 * Part of: UI. Rendered by App.tsx inside LanguageContext; reads its words from i18n.ts.
 */
import { useId } from 'react'
import type { Language } from '../api'
import { useLanguage, useT, type TextKey } from '../i18n'

const LANGUAGES: { value: Language; label: TextKey }[] = [
  { value: 'hinglish', label: 'language.hinglish' },
  { value: 'english', label: 'language.english' },
]

type HeaderProps = {
  /** Given on the upload page only: then the language switch shows. */
  onLanguageChange?: (language: Language) => void
}

/** The page header. The brand is not a link: there is no home page to go to, and leaving a session is its own button. */
export default function Header({ onLanguageChange }: HeaderProps) {
  const t = useT()
  const language = useLanguage()
  return (
    <header className="border-b border-line">
      <div className="mx-auto flex max-w-wide items-center gap-3 px-gutter py-3">
        <LogoTile />
        <p className="text-heading font-semibold tracking-tight">{t('app.name')}</p>
        <div className="ml-auto">
          {onLanguageChange ? (
            <LanguageSwitch value={language} onChange={onLanguageChange} />
          ) : (
            <p className="text-small font-medium text-ink-muted">
              <span className="sr-only">{t('language.legend')}: </span>
              {t(LANGUAGES.find((option) => option.value === language)?.label ?? 'language.english')}
            </p>
          )}
        </div>
      </div>
    </header>
  )
}

/** The mark: a rounded indigo square holding a line of steps that turns at a dot and carries on upward. Decorative. */
function LogoTile() {
  return (
    <span className="grid size-10 shrink-0 place-items-center rounded-control bg-action text-on-action" aria-hidden="true">
      <svg
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth={2}
        strokeLinecap="round"
        strokeLinejoin="round"
        focusable="false"
        className="size-6"
      >
        <path d="M4 17.5 9.5 12l3 3L19 8.5" />
        <path d="M14.5 8.5H19V13" />
        <circle cx="9.5" cy="12" r="1.6" fill="currentColor" stroke="none" />
      </svg>
    </span>
  )
}

type LanguageSwitchProps = {
  value: Language
  onChange: (language: Language) => void
}

/** Hinglish or English for every screen and for the help that follows. The chosen one carries a tick, not just colour. */
function LanguageSwitch({ value, onChange }: LanguageSwitchProps) {
  const t = useT()
  const name = useId()
  return (
    <fieldset className="shrink-0">
      <legend className="sr-only">{t('language.legend')}</legend>
      <div className="segmented">
        {LANGUAGES.map((option) => (
          <label key={option.value}>
            <input
              type="radio"
              name={name}
              value={option.value}
              checked={value === option.value}
              onChange={() => onChange(option.value)}
              className="sr-only"
            />
            <span className="segment px-3">
              {value === option.value && (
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
                  <path d="m5 12 5 5 9-10" />
                </svg>
              )}
              {t(option.label)}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  )
}
