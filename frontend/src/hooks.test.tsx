import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useCandidates } from "./hooks";
import type { CandidatesResponse } from "./types";

function response(anchor: string): CandidatesResponse {
  return { anchor_id: anchor, cap: 0.6, method: "exact", anchor_faces: 1, candidate_faces: 0, survivors: 0, seconds: 0, assignment_generation: 0, candidates: [] };
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("useCandidates", () => {
  it("applies a late answer for an earlier anchor to nothing, even when the request ignores its abort", async () => {
    const pending = new Map<string, (value: unknown) => void>();
    const requests: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) => {
        requests.push(url);
        return new Promise((resolve) => pending.set(url, resolve));
      }),
    );
    const answer = (anchor: string) =>
      pending.get(`/api/candidates?anchor=${anchor}`)?.({ ok: true, status: 200, json: () => Promise.resolve(response(anchor)) });

    const { result, rerender } = renderHook(({ anchor }) => useCandidates(anchor), { initialProps: { anchor: "a" } });
    rerender({ anchor: "b" });
    expect(requests).toEqual(["/api/candidates?anchor=a", "/api/candidates?anchor=b"]);
    await act(async () => answer("b"));
    await waitFor(() => expect(result.current.data?.anchor_id).toBe("b"));
    await act(async () => answer("a"));
    expect(result.current.data?.anchor_id).toBe("b");
  });

  it("keeps the previous result while the next anchor loads and makes one request per anchor", async () => {
    const fetchMock = vi.fn((url: string) => {
      const anchor = new URL(url, "http://x").searchParams.get("anchor") ?? "";
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(response(anchor)) });
    });
    vi.stubGlobal("fetch", fetchMock);
    const { result, rerender } = renderHook(({ anchor }) => useCandidates(anchor), { initialProps: { anchor: "a" } });
    await waitFor(() => expect(result.current.data?.anchor_id).toBe("a"));
    rerender({ anchor: "b" });
    expect(result.current.loading).toBe(true);
    expect(result.current.data?.anchor_id).toBe("a");
    await waitFor(() => expect(result.current.data?.anchor_id).toBe("b"));
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("reports a failure and retries", async () => {
    let fail = true;
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve(fail ? { ok: false, status: 500, json: () => Promise.resolve({}) } : { ok: true, status: 200, json: () => Promise.resolve(response("a")) }),
      ),
    );
    const { result } = renderHook(() => useCandidates("a"));
    await waitFor(() => expect(result.current.error).toContain("HTTP 500"));
    fail = false;
    act(() => result.current.retry());
    await waitFor(() => expect(result.current.data?.anchor_id).toBe("a"));
    expect(result.current.error).toBeNull();
  });
});

describe("useJson after a cache clear", () => {
  it("fetches again in a child whose parent clears the cache in its effect", async () => {
    const { clearJsonCache, useJson } = await import("./hooks");
    const { useEffect } = await import("react");
    const { render, screen } = await import("@testing-library/react");
    const fetchMock = vi.fn(() => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ name: "x" }) }));
    vi.stubGlobal("fetch", fetchMock);
    // Warm the cache so the child's first effect finds an answer and skips its fetch.
    const warm = renderHook(() => useJson<{ name: string }>("/api/warm"));
    await waitFor(() => expect(warm.result.current.data?.name).toBe("x"));
    warm.unmount();
    fetchMock.mockClear();

    function Child() {
      const state = useJson<{ name: string }>("/api/warm");
      return <p>{state.loading ? "loading" : (state.data?.name ?? "none")}</p>;
    }
    function Parent() {
      useEffect(() => clearJsonCache(), []);
      return <Child />;
    }
    render(<Parent />);
    await waitFor(() => expect(screen.getByText("x")).toBeTruthy());
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
