// Undo/redo for the map document. commit() records a step; live() changes the current value during a drag without
// recording (the step is recorded at the first live() after checkpoint(), so a click without movement adds nothing).
import { useCallback, useRef, useState } from 'react'

const LIMIT = 200

export type History<T> = {
  value: T
  commit: (next: T) => void
  live: (next: T) => void
  checkpoint: () => void
  undo: () => void
  redo: () => void
  reset: (next: T) => void
  canUndo: boolean
  canRedo: boolean
}

export function useHistory<T>(initial: T): History<T> {
  const [state, setState] = useState<{ past: T[]; value: T; future: T[] }>({ past: [], value: initial, future: [] })
  const pending = useRef(false)
  const commit = useCallback((next: T) => {
    pending.current = false
    setState((s) => (next === s.value ? s : { past: [...s.past, s.value].slice(-LIMIT), value: next, future: [] }))
  }, [])
  const live = useCallback((next: T) => {
    setState((s) => {
      if (pending.current) {
        pending.current = false
        return { past: [...s.past, s.value].slice(-LIMIT), value: next, future: [] }
      }
      return { ...s, value: next }
    })
  }, [])
  const checkpoint = useCallback(() => {
    pending.current = true
  }, [])
  const undo = useCallback(() => {
    pending.current = false
    setState((s) => (s.past.length ? { past: s.past.slice(0, -1), value: s.past[s.past.length - 1], future: [s.value, ...s.future] } : s))
  }, [])
  const redo = useCallback(() => {
    pending.current = false
    setState((s) => (s.future.length ? { past: [...s.past, s.value], value: s.future[0], future: s.future.slice(1) } : s))
  }, [])
  const reset = useCallback((next: T) => {
    pending.current = false
    setState({ past: [], value: next, future: [] })
  }, [])
  return { value: state.value, commit, live, checkpoint, undo, redo, reset, canUndo: state.past.length > 0, canRedo: state.future.length > 0 }
}
