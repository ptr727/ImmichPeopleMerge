import { describe, expect, it } from "vitest";
import { FACE_CROP_VERSION, detailText, faceUrl } from "./api";

describe("detailText", () => {
  it("reads a string detail", () => {
    expect(detailText({ detail: "A merge is already running" }, 409)).toBe("A merge is already running");
  });

  it("joins validation items", () => {
    expect(detailText({ detail: [{ msg: "field required" }, { msg: "bad id" }] }, 422)).toBe("field required; bad id");
  });

  it("reads the store's error object", () => {
    expect(detailText({ detail: { state: "loading", error: null } }, 503)).toBe("The server answered HTTP 503");
    expect(detailText({ detail: { state: "error", error: "no database" } }, 503)).toBe("no database");
  });

  it("falls back to the status", () => {
    expect(detailText(null, 502)).toBe("The server answered HTTP 502");
  });
});

describe("faceUrl", () => {
  it("carries the size and the crop version, so a crop cached before a rule change is never reused", () => {
    expect(FACE_CROP_VERSION).toBeGreaterThan(1);
    expect(faceUrl("face a/1", 320)).toBe(`/img/face/face%20a%2F1?s=320&v=${FACE_CROP_VERSION}`);
  });
});
