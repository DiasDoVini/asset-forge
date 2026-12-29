// When each project was last opened in this browser; Home and the project switcher order by it.
const KEY = 'forge.recent-projects'

function opened(): Record<string, number> {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) ?? '{}')
    return v && typeof v === 'object' && !Array.isArray(v) ? v : {}
  } catch {
    return {}
  }
}

export function rememberProject(slug: string) {
  try {
    localStorage.setItem(KEY, JSON.stringify({ ...opened(), [slug]: Date.now() }))
  } catch { /* private mode: the order just is not kept */ }
}

/** Latest activity first: opened here, something created in it (`jobs`) or the creation of the project. */
export function byRecent<T extends { slug: string; created: string }>(projects: T[], jobs: { created: string; request: { project: string } }[] = []): T[] {
  const last: Record<string, number> = opened()
  for (const j of jobs) last[j.request.project] = Math.max(last[j.request.project] ?? 0, Date.parse(j.created) || 0)
  const at = (p: T) => Math.max(last[p.slug] ?? 0, Date.parse(p.created) || 0)
  return [...projects].sort((a, b) => at(b) - at(a))
}

/** Libraries of ready models created by the map editor: they are not games of the user. */
export const isKit = (p: { slug: string }) => p.slug.startsWith('map-kit-')
