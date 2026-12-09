import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import Busy from "./Busy";

afterEach(cleanup);

describe("Busy", () => {
  it("shows a label with a Cancel button, announced as a status, and no progress bar", () => {
    const cancel = vi.fn();
    render(<Busy label="Finding candidates for Ann" onCancel={cancel} />);
    expect(screen.getByRole("status").textContent).toContain("Finding candidates for Ann");
    expect(screen.queryByRole("progressbar")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(cancel).toHaveBeenCalledTimes(1);
  });

  it("carries both the turning spinner and the still icon, so reduced motion only has to pick one", () => {
    const { container } = render(<Busy label="Working" onCancel={() => undefined} />);
    expect(container.querySelector(".busy-spinner")).not.toBeNull();
    expect(container.querySelector(".busy-still")).not.toBeNull();
  });

  it("waits on Cancel once cancelling", () => {
    const cancel = vi.fn();
    render(<Busy label="Working" cancelling onCancel={cancel} />);
    const button = screen.getByRole("button") as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    expect(screen.getByRole("status").textContent).toContain("Working, cancelling");
  });
});
