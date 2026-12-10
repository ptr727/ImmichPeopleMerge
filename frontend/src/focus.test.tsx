import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import Modal from "./Modal";
import PeopleBrowser, { type BrowserSession } from "./PeopleBrowser";
import { DEFAULT_PEOPLE_QUERY } from "./people";
import ShortcutHelp from "./ShortcutHelp";
import { IdleObserver } from "./testStubs";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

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

describe("global shortcuts", () => {
  beforeEach(() => {
    vi.stubGlobal("ResizeObserver", IdleObserver);
  });

  const session: BrowserSession = {
    controls: { search: "", named: "all", hidden: false, minFaces: 0, sort: "faces", density: "medium", focusIndex: 0 },
    change: () => {},
    query: DEFAULT_PEOPLE_QUERY,
    listing: { total: 0, pages: new Map(), error: null, ensure: () => {} },
    scroll: { current: 0 },
    invalidate: () => {},
  };

  it("leave focus in an open modal and open no help dialog", () => {
    render(
      <>
        <PeopleBrowser session={session} onOpen={() => {}} />
        <Modal title="Run" footer={<button>Stop</button>}>
          <p>progress</p>
        </Modal>
      </>,
    );
    const dialog = screen.getByTestId("merge-dialog");
    dialog.focus();
    fireEvent.keyDown(dialog, { key: "/" });
    fireEvent.keyDown(dialog, { key: "?" });
    expect(document.activeElement).toBe(dialog);
    expect(screen.getAllByRole("dialog")).toEqual([dialog]);
  });

  it("still open the help dialog when no modal is open", () => {
    render(<PeopleBrowser session={session} onOpen={() => {}} />);
    fireEvent.keyDown(document.body, { key: "?" });
    expect(screen.getByRole("dialog")).toBeTruthy();
  });
});
