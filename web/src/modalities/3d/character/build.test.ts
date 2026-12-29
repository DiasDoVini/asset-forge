import { describe, expect, it } from "vitest"

import { EMPTY_ITEM, itemParams, rowsOf, stepParts, vec3, verdicts } from "./build"

describe("character build form", () => {
  it("turns the item rows into params and back", () => {
    const rows = [
      { ...EMPTY_ITEM, name: "sword", description: "long sword", size: "1.1", offset: "0, 0.1, -2", rotation: "bad" },
      { ...EMPTY_ITEM, name: "  " },
    ]
    const params = itemParams(rows)
    expect(params).toEqual([{ name: "sword", slot: "hand_r", description: "long sword", in_concept: true, placement: { size: 1.1, offset: [0, 0.1, -2] } }])
    expect(rowsOf(params)[0]).toMatchObject({ name: "sword", size: "1.1", offset: "0, 0.1, -2", rotation: "" })
    expect(rowsOf(undefined)).toEqual([])
  })

  it("reads vectors", () => {
    expect(vec3("1 2 3")).toEqual([1, 2, 3])
    expect(vec3("1, x, 3")).toBeNull()
    expect(vec3("")).toBeNull()
  })

  it("splits verdicts and step names", () => {
    expect(verdicts({ head_ref: "approve", body_ref: "redo", assembly: undefined })).toEqual({ approve: ["head_ref"], redo: ["body_ref"] })
    expect(stepParts("item_3d:pointed-hat")).toEqual({ kind: "item_3d", item: "pointed hat" })
  })
})
