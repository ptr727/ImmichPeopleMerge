import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, FACE_CROP_VERSION, detailText, faceUrl, postJson, putJson } from "./api";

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

describe("postJson and putJson", () => {
  afterEach(() => vi.unstubAllGlobals());

  const answer = (status: number, body: string) =>
    vi.fn().mockResolvedValue({ ok: status < 400, status, text: () => Promise.resolve(body) });

  it("send the method and the JSON body and return the parsed answer", async () => {
    const fetchMock = answer(200, '{"ok":true}');
    vi.stubGlobal("fetch", fetchMock);
    await expect(putJson("/api/x", { a: 1 })).resolves.toEqual({ ok: true });
    await postJson("/api/y", { b: 2 });
    expect(fetchMock.mock.calls[0][1]).toMatchObject({ method: "PUT", body: '{"a":1}' });
    expect(fetchMock.mock.calls[1][1]).toMatchObject({ method: "POST", body: '{"b":2}' });
  });

  it("throw the server's detail, and the status when the body is not JSON", async () => {
    vi.stubGlobal("fetch", answer(409, '{"detail":"Not now"}'));
    await expect(putJson("/api/x", {})).rejects.toMatchObject({ status: 409, message: "Not now" });
    vi.stubGlobal("fetch", answer(502, "<html>"));
    const error: unknown = await postJson("/api/x", {}).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).message).toBe("The server answered HTTP 502");
  });
});
