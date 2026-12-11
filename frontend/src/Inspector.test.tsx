import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearJsonCache } from "./hooks";
import Inspector from "./Inspector";
import type { AssetFace, AssetFaces, Box, Candidate } from "./types";

let frameSize = { width: 0, height: 0 };

class SizedObserver {
  private readonly callback: ResizeObserverCallback;
  constructor(callback: ResizeObserverCallback) {
    this.callback = callback;
  }
  observe(): void {
    this.callback([{ contentRect: frameSize } as ResizeObserverEntry], this as unknown as ResizeObserver);
  }
  unobserve(): void {}
  disconnect(): void {}
}

function serve(asset: AssetFaces | null): void {
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      if (url.startsWith("/api/assets/")) {
        return Promise.resolve(
          asset === null
            ? { ok: false, status: 500, json: () => Promise.resolve({ detail: "Down" }) }
            : { ok: true, status: 200, json: () => Promise.resolve(structuredClone(asset)) },
        );
      }
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ person_id: "anchor", total: 0, faces: [] }) });
    }),
  );
}

function candidate(assetId: string): Candidate {
  return {
    kind: "face",
    id: "before",
    person_id: null,
    name: null,
    is_hidden: false,
    face_count: 2,
    best_distance: 0.2,
    best_face: { id: "before", asset_id: assetId, box: [0, 0, 1, 1] },
    anchor_face_id: "anchor-face",
    in_cap_count: 1,
    photo_date: "2020-01-01T00:00:00",
    co_occurrence: 0,
    in_cap_distances: [0.2],
    known_companions: 0,
  };
}

function show(assetId: string): void {
  render(<Inspector candidate={candidate(assetId)} anchor={null} anchorId="anchor" externalUrl={null} maxDistance={0.5} onOpenLightbox={vi.fn()} />);
}

const face = (id: string, box: Box, width: number, height: number, boxEdited: boolean): AssetFace => ({
  id,
  box,
  image_width: width,
  image_height: height,
  person_id: null,
  name: null,
  is_hidden: false,
  box_edited: boxEdited,
});

const photo = () => within(screen.getByTestId("photo-frame")).queryByRole("img", { name: "Source photo" });

beforeEach(() => vi.stubGlobal("ResizeObserver", SizedObserver));

afterEach(() => {
  cleanup();
  clearJsonCache();
  vi.unstubAllGlobals();
});

describe("Inspector source photo", () => {
  it("shows the edited preview of a rotate-edited asset with boxes from both spaces on the face", async () => {
    frameSize = { width: 300, height: 400 };
    serve({
      asset_id: "turned",
      photo_date: "2020-01-01T00:00:00",
      edited: true,
      edit_angle: 90,
      faces: [face("before", [40, 30, 120, 90], 400, 300, false), face("after", [210, 40, 270, 120], 300, 400, true)],
    });
    show("turned");
    await waitFor(() => expect(screen.getAllByTestId("face-box")).toHaveLength(2));
    expect(photo()?.getAttribute("src")).toBe("/img/asset/turned?size=preview&edited=true&a=90");
    const rects = screen.getAllByTestId("face-box").map((node) => [node.style.left, node.style.top, node.style.width, node.style.height].map((value) => parseFloat(value)));
    expect(rects).toEqual([
      [210, 40, 60, 80],
      [210, 40, 60, 80],
    ]);
  });

  it("falls back to the unedited preview with no boxes when the asset's faces cannot be read", async () => {
    serve(null);
    show("down");
    await waitFor(() => expect(photo()?.getAttribute("src")).toBe("/img/asset/down?size=preview"));
    expect(screen.queryAllByTestId("face-box")).toHaveLength(0);
  });
});
