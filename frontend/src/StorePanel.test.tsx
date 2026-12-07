import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import StorePanel from "./StorePanel";
import type { StoreStatus } from "./types";

afterEach(cleanup);

const failed: StoreStatus = {
  state: "error",
  error: "RuntimeError: database is gone",
  faces: 0,
  people: 0,
  named_people: 0,
  loose_faces: 0,
  dimension: 0,
  assignment_generation: 0,
};

describe("StorePanel in the error state", () => {
  it("offers a retry and shows why a retry itself failed", () => {
    const retry = vi.fn();
    render(<StorePanel store={failed} fetchError="Refresh failed with HTTP 503" expectedFaces={null} onRetry={retry} />);
    expect(screen.getByText("RuntimeError: database is gone")).toBeTruthy();
    expect(screen.getByTestId("refresh-error").textContent).toContain("HTTP 503");
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(retry).toHaveBeenCalledTimes(1);
  });
});
