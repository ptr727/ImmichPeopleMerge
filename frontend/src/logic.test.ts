import { describe, expect, it } from "vitest";
import {
  bandIndex,
  applyRange,
  bandLabel,
  boxRect,
  buildRows,
  columnsFor,
  filterCandidates,
  firstMatching,
  nearestVisible,
  fitRect,
  histogram,
  isCurrentResponse,
  moveFocus,
  rangeIds,
  selectionCounts,
  sliderBounds,
  sortCandidates,
  toggled,
  withIds,
  withoutIds,
  zoomTransform,
  type Filters,
} from "./logic";
import type { Candidate } from "./types";

function candidate(id: string, distance: number, extra: Partial<Candidate> = {}): Candidate {
  return {
    kind: "person",
    id,
    person_id: id,
    name: null,
    is_hidden: false,
    face_count: 1,
    best_distance: distance,
    best_face: { id: `f-${id}`, asset_id: `a-${id}`, box: [0, 0, 10, 10] },
    anchor_face_id: "anchor-face",
    in_cap_count: 1,
    photo_date: "2020-01-01T00:00:00",
    co_occurrence: 0,
    ...extra,
  };
}

const open: Filters = { kind: "both", unnamedOnly: false, includeHidden: true, minFaces: 1, maxDistance: 1 };

describe("banding", () => {
  it("puts an exact band edge in the upper band and labels the band", () => {
    expect(bandIndex(0.3)).toBe(6);
    expect(bandIndex(0.35)).toBe(7);
    expect(bandIndex(0.349)).toBe(6);
    expect(bandLabel(6)).toBe("0.30 to 0.35");
  });

  it("emits a header per band followed by card rows of the column count", () => {
    const visible = [0.31, 0.32, 0.33, 0.36].map((d, i) => candidate(`c${i}`, d));
    const rows = buildRows(visible, "distance", 2);
    expect(rows).toEqual([
      { type: "band", band: 6, count: 3, first: 0, last: 2 },
      { type: "cards", first: 0, last: 1 },
      { type: "cards", first: 2, last: 2 },
      { type: "band", band: 7, count: 1, first: 3, last: 3 },
      { type: "cards", first: 3, last: 3 },
    ]);
  });

  it("uses one header-less list for a non-distance sort", () => {
    const visible = [0.31, 0.41, 0.51].map((d, i) => candidate(`c${i}`, d));
    expect(buildRows(visible, "faces", 2)).toEqual([
      { type: "cards", first: 0, last: 1 },
      { type: "cards", first: 2, last: 2 },
    ]);
    expect(buildRows([], "distance", 3)).toEqual([]);
  });

  it("derives the column count from the width and keeps at least one", () => {
    expect(columnsFor(1000, 100, 8)).toBe(9);
    expect(columnsFor(50, 100, 8)).toBe(1);
  });
});

describe("filtering and sorting", () => {
  const list = [
    candidate("a", 0.2),
    candidate("b", 0.3, { name: "Named" }),
    candidate("c", 0.35, { is_hidden: true, face_count: 5 }),
    candidate("d", 0.5, { kind: "face", person_id: null }),
  ];

  it("applies the distance, kind, name, hidden, and face-count filters", () => {
    expect(filterCandidates(list, { ...open, maxDistance: 0.3 }).map((c) => c.id)).toEqual(["a", "b"]);
    expect(filterCandidates(list, { ...open, kind: "face" }).map((c) => c.id)).toEqual(["d"]);
    expect(filterCandidates(list, { ...open, unnamedOnly: true }).map((c) => c.id)).toEqual(["a", "c", "d"]);
    expect(filterCandidates(list, { ...open, includeHidden: false }).map((c) => c.id)).toEqual(["a", "b", "d"]);
    expect(filterCandidates(list, { ...open, minFaces: 2 }).map((c) => c.id)).toEqual(["c"]);
  });

  it("keeps a candidate exactly at the slider value", () => {
    expect(filterCandidates([candidate("x", 0.3)], { ...open, maxDistance: 0.3 })).toHaveLength(1);
  });

  it("sorts by distance, face count, and date without mutating the input", () => {
    const before = list.map((c) => c.id);
    expect(sortCandidates(list, "faces")[0].id).toBe("c");
    const dated = [
      candidate("o", 0.2, { photo_date: "2010-01-01T00:00:00" }),
      candidate("n", 0.4, { photo_date: "2022-01-01T00:00:00" }),
    ];
    expect(sortCandidates(dated, "date").map((c) => c.id)).toEqual(["n", "o"]);
    expect(sortCandidates([...list].reverse(), "distance").map((c) => c.id)).toEqual(before);
    expect(list.map((c) => c.id)).toEqual(before);
  });
});

describe("focus movement", () => {
  const visible = [0.31, 0.32, 0.33, 0.36, 0.37].map((d, i) => candidate(`c${i}`, d));
  const rows = buildRows(visible, "distance", 2);

  it("moves along a row and across rows keeping the column", () => {
    expect(moveFocus(rows, 5, 0, "ArrowRight")).toBe(1);
    expect(moveFocus(rows, 5, 0, "ArrowDown")).toBe(2);
    expect(moveFocus(rows, 5, 1, "ArrowDown")).toBe(2);
    expect(moveFocus(rows, 5, 2, "ArrowUp")).toBe(0);
  });

  it("steps over a band header and clamps at the edges", () => {
    expect(moveFocus(rows, 5, 2, "ArrowDown")).toBe(3);
    expect(moveFocus(rows, 5, 4, "ArrowUp")).toBe(2);
    expect(moveFocus(rows, 5, 0, "ArrowLeft")).toBe(0);
    expect(moveFocus(rows, 5, 4, "ArrowRight")).toBe(4);
    expect(moveFocus(rows, 5, 4, "ArrowDown")).toBe(4);
    expect(moveFocus(rows, 5, -1, "ArrowRight")).toBe(0);
    expect(moveFocus([], 0, -1, "ArrowRight")).toBe(-1);
  });
});

describe("selection", () => {
  const visible = ["a", "b", "c", "d"].map((id, i) => candidate(id, 0.3 + i / 100));

  it("selects a range in either direction and skips dismissed cards", () => {
    expect(rangeIds(visible, 0, 2, new Set())).toEqual(["a", "b", "c"]);
    expect(rangeIds(visible, 3, 1, new Set(["c"]))).toEqual(["b", "d"]);
    expect(rangeIds(visible, -4, 99, new Set())).toHaveLength(4);
  });

  it("toggles and edits without mutating the source set", () => {
    const base = new Set(["a"]);
    expect([...toggled(base, "b")]).toEqual(["a", "b"]);
    expect([...toggled(base, "a")]).toEqual([]);
    expect([...withIds(base, ["b", "c"])]).toEqual(["a", "b", "c"]);
    expect([...withoutIds(new Set(["a", "b"]), ["a"])]).toEqual(["b"]);
    expect([...base]).toEqual(["a"]);
  });

  it("counts selected cards that the slider hides apart from the visible ones", () => {
    const counts = selectionCounts(new Set(["a", "d", "gone"]), visible.slice(0, 2));
    expect(counts.visible.map((c) => c.id)).toEqual(["a"]);
    expect(counts.outOfView).toBe(2);
  });
});

describe("slider and histogram", () => {
  it("floors the smallest distance to a band and defaults to 0.40 or the cap", () => {
    const list = [candidate("a", 0.237), candidate("b", 0.5)];
    expect(sliderBounds(list, 0.6)).toEqual({ min: 0.2, max: 0.6, initial: 0.4 });
    expect(sliderBounds(list, 0.35).initial).toBe(0.35);
  });

  it("keeps a nonempty track when the smallest distance reaches the cap", () => {
    expect(sliderBounds([candidate("a", 0.3)], 0.3)).toEqual({ min: 0.25, max: 0.3, initial: 0.3 });
    expect(sliderBounds([], 0.6).min).toBe(0);
  });

  it("counts best distances in 0.01 bins", () => {
    const bins = histogram([candidate("a", 0.2), candidate("b", 0.205), candidate("c", 0.211)], 0.2, 0.25);
    expect(bins).toHaveLength(5);
    expect(bins.slice(0, 2)).toEqual([2, 1]);
  });
});

describe("stale responses", () => {
  it("accepts only a response for the current anchor", () => {
    expect(isCurrentResponse("a", "a")).toBe(true);
    expect(isCurrentResponse("a", "b")).toBe(false);
    expect(isCurrentResponse("a", null)).toBe(false);
  });
});

describe("photo geometry", () => {
  it("fits a landscape image into a frame and letterboxes it", () => {
    expect(fitRect(400, 400, 4000, 2000)).toEqual({ x: 0, y: 100, w: 400, h: 200 });
    expect(fitRect(0, 400, 4000, 2000)).toEqual({ x: 0, y: 0, w: 0, h: 0 });
  });

  it("scales a box by the rendered size over the image size", () => {
    const shown = fitRect(400, 400, 4000, 2000);
    expect(boxRect([1000, 500, 2000, 1500], 4000, 2000, shown)).toEqual({ x: 100, y: 150, w: 100, h: 100 });
  });

  it("centres the zoomed face in the viewport when the photo has room", () => {
    const shown = { x: 0, y: 0, w: 2000, h: 1600 };
    const face = { x: 900, y: 700, w: 200, h: 200 };
    const view = { width: 1000, height: 800 };
    const { scale, x, y } = zoomTransform(view, shown, face);
    expect(scale).toBeCloseTo(1.6);
    expect(x + 1000 * scale).toBeCloseTo(500);
    expect(y + 800 * scale).toBeCloseTo(400);
  });

  it("keeps the zoomed photo covering the viewport at an edge and centres a small one", () => {
    const shown = { x: 0, y: 100, w: 400, h: 200 };
    const view = { width: 1000, height: 800 };
    const edge = zoomTransform(view, shown, { x: 0, y: 100, w: 100, h: 100 });
    expect(edge.x).toBeCloseTo(0);
    expect(zoomTransform(view, shown, { x: 0, y: 100, w: 400, h: 200 })).toEqual({ scale: 1, x: 300, y: 200 });
  });
});

describe("range selection", () => {
  const visible = ["a", "b", "c", "d", "e"].map((id, i) => candidate(id, 0.3 + i / 100));

  it("grows and shrinks with the focus because it is recomputed from the base", () => {
    const base = new Set(["e"]);
    expect([...applyRange(base, visible, 1, 3, new Set())].sort()).toEqual(["b", "c", "d", "e"]);
    expect([...applyRange(base, visible, 1, 2, new Set())].sort()).toEqual(["b", "c", "e"]);
    expect([...applyRange(base, visible, 1, 1, new Set())].sort()).toEqual(["b", "e"]);
  });
});

describe("hidden focus", () => {
  const sorted = ["a", "b", "c", "d", "e"].map((id, i) => candidate(id, 0.3 + i / 100));

  it("moves to the visible card nearest the hidden one", () => {
    expect(nearestVisible(sorted, [sorted[0], sorted[1]], "e")).toBe(1);
    expect(nearestVisible(sorted, [sorted[0], sorted[4]], "b")).toBe(0);
    expect(nearestVisible(sorted, [], "b")).toBe(-1);
  });

  it("finds the default inspector card without looking at the slider", () => {
    expect(firstMatching(sorted, open)?.id).toBe("a");
    expect(firstMatching(sorted, { ...open, minFaces: 9 })).toBeNull();
  });
});
