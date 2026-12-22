// UI translations. English is the source language and the English text is the lookup key: tr('Save version').
// The language is loaded once, before the app modules are evaluated (see main.tsx), so tr() also works in module-level
// tables; switching languages reloads the page.

export type Language = 'en' | 'pt-BR'
export type LanguageInfo = { language: Language; saved: Language | null; languages: Record<Language, string>; env?: string | null }

const LOADERS: Partial<Record<Language, () => Promise<{ default: Record<string, string> }>>> = {
  'pt-BR': () => import('./locales/pt-BR.json'),
}

let catalog: Record<string, string> = {}
let current: Language = 'en'

export const language = () => current

/** Translates `text` to the current language and fills in its {placeholders}. Without values the text is used as is. */
export function tr(text: string, values?: Record<string, unknown>): string {
  const out = catalog[text] ?? text
  if (!values) return out
  return out.replace(/\{\{|\}\}|\{(\w+)\}/g, (m, name: string | undefined) =>
    name === undefined ? m[0] : name in values ? String(values[name]) : m)
}

export async function setLanguage(lang: Language) {
  catalog = LOADERS[lang] ? (await LOADERS[lang]!()).default : {}
  current = lang
  if (typeof document !== 'undefined') document.documentElement.lang = lang
}

const LAST = 'forge.language'

/** Uses the server's language (Options screen, FORGE_LANG or the operating system). While the server does not answer
 * (offline or busy), the last one used in this browser, or the browser's own. */
export async function initLanguage() {
  let lang: Language = navigator.language.toLowerCase().startsWith('pt') ? 'pt-BR' : 'en'
  const last = localStorage.getItem(LAST)
  if (last === 'en' || last === 'pt-BR') lang = last
  try {
    const r = await fetch('/api/language', { signal: AbortSignal.timeout(2000) })
    if (r.ok) lang = ((await r.json()) as LanguageInfo).language
    localStorage.setItem(LAST, lang)
  } catch {
    // no answer: keep the last known language
  }
  await setLanguage(lang)
}
