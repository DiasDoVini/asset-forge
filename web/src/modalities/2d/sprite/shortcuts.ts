// Configurable sprite editor shortcuts (like Aseprite's / Pixelorama's Edit ▸ Keyboard Shortcuts). Each action has one or more
// combinations ("Ctrl+Shift+Z"); the user changes them in the dialog and they are saved in the browser. Context keys (Space to
// pan, Esc, Enter closing a polygon, Delete, Tab in the tilemap) stay fixed.
import { useEffect, useState } from 'react'
import { TOOL_DEFS } from './tools'
import { tr } from '@/core/i18n'

export type Action = { id: string; title: string; group: string; keys: string[] }

const A = (group: string, id: string, title: string, ...keys: string[]): Action => ({ id, title, group, keys })

export const ACTIONS: Action[] = [
  A(tr('File'), 'save', tr('Save version'), 'Ctrl+S'),
  A(tr('Edit'), 'undo', tr('Undo'), 'Ctrl+Z'),
  A(tr('Edit'), 'redo', tr('Redo'), 'Ctrl+Y', 'Ctrl+Shift+Z'),
  A(tr('Edit'), 'copy', tr('Copy'), 'Ctrl+C'),
  A(tr('Edit'), 'copy_merged', tr('Copy merged (all layers)'), 'Ctrl+Shift+C'),
  A(tr('Edit'), 'cut', tr('Cut'), 'Ctrl+X'),
  A(tr('Edit'), 'paste', tr('Paste'), 'Ctrl+V'),
  A(tr('Edit'), 'transform', tr('Transform selection'), 'Ctrl+T'),
  A(tr('Selection'), 'select_all', tr('Select all'), 'Ctrl+A'),
  A(tr('Selection'), 'deselect', tr('Deselect'), 'Ctrl+D'),
  A(tr('Selection'), 'invert_sel', tr('Invert selection'), 'Ctrl+Shift+I'),
  A(tr('Frames'), 'new_frame', tr('New empty frame'), 'Alt+N'),
  A(tr('Frames'), 'dup_frame', tr('Duplicate frame'), 'Alt+D'),
  A(tr('Frames'), 'prev_frame', tr('Previous frame'), ','),
  A(tr('Frames'), 'next_frame', tr('Next frame'), '.'),
  A(tr('Frames'), 'first_frame', tr('First frame'), 'Home'),
  A(tr('Frames'), 'last_frame', tr('Last frame'), 'End'),
  A(tr('Frames'), 'play', tr('Play / pause'), 'Enter'),
  A(tr('Frames'), 'onion', 'Onion skin', 'F3'),
  A(tr('Layers'), 'new_layer', tr('New layer'), 'Shift+N'),
  A(tr('Color'), 'swap_colors', tr('Swap foreground and background colors'), 'X'),
  A(tr('Display'), 'zoom_in', tr('Zoom in'), '+', '='),
  A(tr('Display'), 'zoom_out', tr('Zoom out'), '-'),
  A(tr('Brush'), 'brush_smaller', tr('Smaller brush'), '['),
  A(tr('Brush'), 'brush_bigger', tr('Larger brush'), ']'),
  ...TOOL_DEFS.map((t) => A(tr('Tools'), `tool:${t.id}`, t.label.replace(/ \(.*\)$/, ''), `${t.shift ? 'Shift+' : ''}${t.key.toUpperCase()}`)),
]

export type Bindings = Record<string, string[]>

const STORE = 'asset-forge:sprite-shortcuts'
const MODS = ['Control', 'Shift', 'Alt', 'Meta', 'AltGraph', 'CapsLock', 'Dead']
const NAMED: Record<string, string> = { ' ': 'Space', arrowleft: 'Left', arrowright: 'Right', arrowup: 'Up', arrowdown: 'Down', escape: 'Esc' }

/** Normalized combination of an event ("Ctrl+Shift+Z"); null if only modifiers. Cmd on Mac counts as Ctrl. */
export function comboOf(e: Pick<KeyboardEvent, 'key' | 'ctrlKey' | 'metaKey' | 'shiftKey' | 'altKey'>): string | null {
  if (MODS.includes(e.key)) return null
  const low = e.key.toLowerCase()
  const key = NAMED[low] ?? (e.key.length === 1 ? e.key.toUpperCase() : e.key[0].toUpperCase() + e.key.slice(1))
  // Shift changes the character of symbols ("{" instead of "["): in those cases Shift is already "inside" the key
  const symbolShifted = e.shiftKey && e.key.length === 1 && !/[a-z0-9]/i.test(e.key)
  return [e.ctrlKey || e.metaKey ? 'Ctrl' : '', e.altKey ? 'Alt' : '', e.shiftKey && !symbolShifted ? 'Shift' : '', key].filter(Boolean).join('+')
}

export const defaults = (): Bindings => Object.fromEntries(ACTIONS.map((a) => [a.id, [...a.keys]]))

export function loadBindings(): Bindings {
  const b = defaults()
  try {
    const saved = JSON.parse(localStorage.getItem(STORE) ?? '{}') as Bindings
    for (const [id, keys] of Object.entries(saved)) if (id in b && Array.isArray(keys)) b[id] = keys.filter((k) => typeof k === 'string')
  } catch {
    // no storage (private window etc.): stays at the defaults
  }
  return b
}

/** Stores only what differs from the defaults (new actions in future versions get the default). */
export function saveBindings(b: Bindings) {
  const d = defaults()
  const diff = Object.fromEntries(Object.entries(b).filter(([id, k]) => JSON.stringify(k) !== JSON.stringify(d[id])))
  try {
    if (Object.keys(diff).length) localStorage.setItem(STORE, JSON.stringify(diff))
    else localStorage.removeItem(STORE)
  } catch {
    // ignore
  }
  window.dispatchEvent(new Event(STORE))
}

/** combination → action (the first in ACTIONS order wins if there is a conflict). */
export function keymap(b: Bindings): Map<string, string> {
  const m = new Map<string, string>()
  for (const a of ACTIONS) for (const k of b[a.id] ?? []) if (!m.has(k)) m.set(k, a.id)
  return m
}

/** Combinations used by more than one action. */
export function conflicts(b: Bindings): Map<string, string[]> {
  const uses = new Map<string, string[]>()
  for (const a of ACTIONS) for (const k of b[a.id] ?? []) uses.set(k, [...(uses.get(k) ?? []), a.id])
  return new Map([...uses].filter(([, ids]) => ids.length > 1))
}

export const keyHint = (b: Bindings, id: string) => (b[id]?.length ? b[id].join(' / ') : tr('no shortcut'))

export function useBindings(): [Bindings, (b: Bindings) => void] {
  const [b, setB] = useState(loadBindings)
  useEffect(() => {
    const on = () => setB(loadBindings())
    window.addEventListener(STORE, on)
    window.addEventListener('storage', on)
    return () => {
      window.removeEventListener(STORE, on)
      window.removeEventListener('storage', on)
    }
  }, [])
  return [b, (n: Bindings) => {
    setB(n)
    saveBindings(n)
  }]
}
