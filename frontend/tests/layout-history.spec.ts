import { describe, expect, it } from 'vitest'
import {
  appendHistory,
  constrainBox,
  redoHistory,
  undoHistory,
} from '../src/composables/layoutHistory'

describe('layout history', () => {
  it('undoes and redoes layout snapshots without losing either branch', () => {
    const initial = { color: 'initial' }
    const edited = { color: 'edited' }
    let past = appendHistory<{ color: string }>([], initial)
    let future: { color: string }[] = []

    const undone = undoHistory(past, future, edited)!
    expect(undone.value).toEqual(initial)
    past = undone.past
    future = undone.future

    const redone = redoHistory(past, future, undone.value)!
    expect(redone.value).toEqual(edited)
    expect(redone.past).toEqual([initial])
    expect(redone.future).toEqual([])
  })

  it('caps retained snapshots to the configured history size', () => {
    let history: number[] = []
    for (let value = 0; value < 60; value++) history = appendHistory(history, value, 50)
    expect(history).toHaveLength(50)
    expect(history[0]).toBe(10)
    expect(history[history.length - 1]).toBe(59)
  })
})

describe('layout box constraints', () => {
  const canvas = { width: 1080, height: 1440 }

  it('keeps dragged boxes inside the canvas', () => {
    const box = { x: 100, y: 200, width: 300, height: 180 }
    expect(constrainBox(box, canvas, 'x', -20)).toMatchObject({ x: 0 })
    expect(constrainBox(box, canvas, 'y', 1400)).toMatchObject({ y: 1260 })
  })

  it('limits resizing to the remaining canvas space', () => {
    const box = { x: 900, y: 1200, width: 100, height: 100 }
    expect(constrainBox(box, canvas, 'width', 500)).toMatchObject({ width: 180 })
    expect(constrainBox(box, canvas, 'height', 500)).toMatchObject({ height: 240 })
  })
})
