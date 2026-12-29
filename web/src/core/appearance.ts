// Look of the interface in this browser; applied before the first paint (main.tsx).
const KEY = 'forge.transparency'

export const reducedTransparency = () => {
  try {
    return localStorage.getItem(KEY) === 'reduced'
  } catch {
    return false
  }
}

export function setReducedTransparency(on: boolean) {
  try {
    if (on) localStorage.setItem(KEY, 'reduced')
    else localStorage.removeItem(KEY)
  } catch { /* private mode: only lasts until the page reloads */ }
  document.documentElement.dataset.transparency = on ? 'reduced' : 'full'
}

export function applyAppearance() {
  document.documentElement.classList.add('dark')
  document.documentElement.dataset.transparency = reducedTransparency() ? 'reduced' : 'full'
}
