/**
 * Tests for i18n.ts: every piece of UI text exists in both languages, is not empty, and uses the same placeholders,
 * and placeholders are filled.
 * Part of: UI tests (Vitest). Talks to i18n.ts only.
 */
import { describe, expect, it } from 'vitest'
import { TEXTS, translator, type TextKey } from './i18n'

/** The {placeholders} in a text, sorted. */
function placeholders(text: string): string[] {
  return Array.from(text.matchAll(/\{(\w+)\}/g), (match) => match[1]).sort()
}

describe('i18n', () => {
  it('has every key in both languages, none empty, with the same placeholders', () => {
    const { english, hinglish } = TEXTS
    expect(Object.keys(hinglish).sort()).toEqual(Object.keys(english).sort())
    for (const key of Object.keys(english) as TextKey[]) {
      expect(english[key].trim(), key).not.toBe('')
      expect(hinglish[key].trim(), key).not.toBe('')
      expect(placeholders(hinglish[key]), key).toEqual(placeholders(english[key]))
    }
  })

  it('fills placeholders in either language', () => {
    expect(translator('english')('confirm.changeLine', { n: 2 })).toBe('Change line 2')
    expect(translator('hinglish')('confirm.changeLine', { n: 2 })).toBe('Line 2 badlo')
  })
})
