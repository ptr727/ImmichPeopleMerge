import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { useRoute } from "./Workbench";

afterEach(() => {
  cleanup();
  window.history.replaceState(null, "", "#");
});

// jsdom fires popstate on history.back() asynchronously, so wait for it.
function back(): Promise<void> {
  return new Promise((resolve) => {
    window.addEventListener("popstate", () => resolve(), { once: true });
    window.history.back();
  });
}

describe("useRoute", () => {
  it("follows go() forward and Back across the pushed entry", async () => {
    window.history.replaceState(null, "", "#/");
    const { result } = renderHook(() => useRoute());
    expect(result.current.anchor).toBeNull();

    act(() => result.current.open("person-a", "unknown"));
    expect(result.current.anchor).toBe("person-a");

    await act(() => back());
    expect(result.current.anchor).toBeNull();
    expect(window.location.hash).toBe("#/");
  });

  it("follows a Back that fires only popstate", () => {
    window.history.replaceState(null, "", "#/");
    const { result } = renderHook(() => useRoute());
    act(() => result.current.open("person-a", "unknown"));
    expect(result.current.anchor).toBe("person-a");

    // Traversal between pushState entries is not guaranteed to fire hashchange, so fire popstate alone.
    act(() => {
      window.history.replaceState(null, "", "#/");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    expect(result.current.anchor).toBeNull();
  });
});
