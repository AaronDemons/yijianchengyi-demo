export interface LayoutBox {
  x: number
  y: number
  width: number
  height: number
}

export interface LayoutCanvas {
  width: number
  height: number
}

export interface HistoryResult<T> {
  value: T
  past: T[]
  future: T[]
}

export function appendHistory<T>(past: T[], value: T, limit = 50): T[] {
  const next = [...past, value]
  return next.slice(Math.max(0, next.length - limit))
}

export function undoHistory<T>(past: T[], future: T[], current: T): HistoryResult<T> | null {
  const value = past[past.length - 1]
  if (value === undefined) return null
  return {
    value,
    past: past.slice(0, -1),
    future: [current, ...future].slice(0, 50),
  }
}

export function redoHistory<T>(past: T[], future: T[], current: T): HistoryResult<T> | null {
  const value = future[0]
  if (value === undefined) return null
  return {
    value,
    past: appendHistory(past, current),
    future: future.slice(1),
  }
}

export function constrainBox(
  box: LayoutBox,
  canvas: LayoutCanvas,
  key: keyof LayoutBox,
  rawValue: number,
): LayoutBox {
  const next = { ...box }
  const value = Number.isFinite(rawValue) ? Math.round(rawValue) : box[key]
  if (key === 'width') next.width = Math.min(canvas.width - next.x, Math.max(1, value))
  else if (key === 'height') next.height = Math.min(canvas.height - next.y, Math.max(1, value))
  else if (key === 'x') next.x = Math.min(canvas.width - next.width, Math.max(0, value))
  else next.y = Math.min(canvas.height - next.height, Math.max(0, value))
  return next
}
