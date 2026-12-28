// Projects opened lately in this browser (Home and the project switcher list them first).
const KEY = 'forge.recent-projects'

export function recentProjects(): string[] {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) ?? '[]')
    return Array.isArray(v) ? v.filter((x) => typeof x === 'string') : []
  } catch {
    return []
  }
}

export function rememberProject(slug: string) {
  try {
    localStorage.setItem(KEY, JSON.stringify([slug, ...recentProjects().filter((s) => s !== slug)].slice(0, 12)))
  } catch { /* private mode: the order just is not kept */ }
}

/** The recent ones first, then the newest. */
export function byRecent<T extends { slug: string; created: string }>(projects: T[]): T[] {
  const order = recentProjects()
  const at = (p: T) => (order.includes(p.slug) ? order.indexOf(p.slug) : order.length)
  return [...projects].sort((a, b) => at(a) - at(b) || b.created.localeCompare(a.created))
}

/** Libraries of ready models created by the map editor: they are not games of the user. */
export const isKit = (p: { slug: string }) => p.slug.startsWith('map-kit-')
