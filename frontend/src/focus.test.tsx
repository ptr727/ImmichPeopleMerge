import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it } from "vitest";
import ShortcutHelp from "./ShortcutHelp";

afterEach(cleanup);

function Host() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button onClick={() => setOpen(true)}>origin</button>
      <button>outside</button>
      {open && <ShortcutHelp onClose={() => setOpen(false)} />}
    </>
  );
}

describe("overlay focus", () => {
  it("takes focus, keeps Tab inside, and returns focus to the opener", () => {
    render(<Host />);
    const origin = screen.getByText("origin");
    origin.focus();
    fireEvent.click(origin);
    const dialog = screen.getByRole("dialog");
    expect(document.activeElement).toBe(dialog);
    const close = screen.getByRole("button", { name: "Close" });
    close.focus();
    fireEvent.keyDown(document, { key: "Tab" });
    expect(dialog.contains(document.activeElement)).toBe(true);
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(dialog.contains(document.activeElement)).toBe(true);
    screen.getByText("outside").focus();
    fireEvent.keyDown(document, { key: "Tab" });
    expect(dialog.contains(document.activeElement)).toBe(true);
    fireEvent.click(close);
    expect(document.activeElement).toBe(origin);
  });
});
