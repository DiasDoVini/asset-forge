import type { LicenseRow } from './api'

/** Rows of the register for a filter (a flag, "third" or "ai") and a search over asset, author, license and AI model. */
export function filterRows(rows: LicenseRow[], flag: string, q: string): LicenseRow[] {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean)
  return rows.filter((r) => {
    if (flag === 'third' ? !r.sources.length : flag === 'ai' ? !r.ai.length : flag && !(r.flags as string[]).includes(flag)) return false
    const text = [r.name, r.slug, r.folder, ...r.sources.flatMap((s) => [s.title, s.author, s.license_name]), ...r.ai.map((a) => a.model)].join(' ').toLowerCase()
    return words.every((w) => text.includes(w))
  })
}
