import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App, { pageFromHash } from "./App";
import { IdleObserver } from "./testStubs";
import type { Status } from "./types";

const status: Status = {
  tool: { version: "1.2.3", config_dir: "/config", settings_error: null },
  settings: {
    schema_version: 1,
    default_distance_cap: 0.6,
    merge_chunk_size: 50,
    dry_run: true,
    theme: "dark",
    allow_immich_config_writes: false,
  },
  immich: {
    url: "http://immich-server.example.invalid:2283",
    external_url: null,
    reachable: true,
    version: "3.4.2",
    error: null,
  },
  key: { present: true, permissions: ["person.merge", "person.read"], error: null },
  admin_key: { present: false, permissions: null, error: null },
  modes: { merge_enabled: false, settings_readable: false, settings_writable: false },
  version_check: { tested_lowest: "3.4.2", tested_highest: "4.0.0", in_range: true, override: false, merge_allowed: true },
  database: {
    reachable: true,
    schema_ok: false,
    missing: ["asset_face.personGroupId"],
    counts: { faces: 1234567 },
    error: null,
  },
};

afterEach(() => {
  cleanup();
  window.location.hash = "";
  vi.unstubAllGlobals();
});

describe("Status page", () => {
  it("renders cards from the status endpoint", async () => {
    window.location.hash = "#/status";
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 200, json: () => Promise.resolve(status) }));
    render(<App />);
    await waitFor(() => expect(screen.getByText("3.4.2")).toBeTruthy());
    expect(screen.getByText("person.merge")).toBeTruthy();
    expect(screen.getByText("1,234,567")).toBeTruthy();
    expect(screen.getByText("asset_face.personGroupId")).toBeTruthy();
    expect(screen.getByText("Settings unavailable")).toBeTruthy();
    expect(screen.getAllByText("Dry-run").length).toBeGreaterThan(0);
  });

  it("tells a version-gated refusal apart from dry run", async () => {
    window.location.hash = "#/status";
    const gated: Status = {
      ...status,
      settings: { ...status.settings, dry_run: false },
      immich: { ...status.immich, version: "9.9.9" },
      version_check: { ...status.version_check, in_range: false, merge_allowed: false },
    };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 200, json: () => Promise.resolve(gated) }));
    render(<App />);
    await waitFor(() => expect(screen.getByText("Merge refused")).toBeTruthy());
    expect(screen.queryByText(/only simulated/)).toBeNull();
    expect(screen.getByText("Live merges are refused on this Immich version.")).toBeTruthy();
    const notes = screen.getAllByText(/Immich 9\.9\.9 is outside the range this release was tested on/);
    expect(notes.length).toBe(1);
    expect(notes[0].textContent).toContain("Set dry_run to true in config/settings.json to simulate merges");
  });

  it("keeps the dry-run badge and the version note when dry run is on and the version is untested", async () => {
    window.location.hash = "#/status";
    const gated: Status = {
      ...status,
      immich: { ...status.immich, version: "9.9.9" },
      version_check: { ...status.version_check, in_range: false, merge_allowed: false },
    };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 200, json: () => Promise.resolve(gated) }));
    render(<App />);
    await waitFor(() => expect(screen.getByText(/Immich 9\.9\.9 is outside the range this release was tested on/)).toBeTruthy());
    expect(screen.getByText(/so live merging is refused\. Set PEOPLEMERGE_ALLOW_UNTESTED_VERSION=true/)).toBeTruthy();
    expect(screen.queryByText("Merge refused")).toBeNull();
    expect(screen.getByText(/dry_run is true in config\/settings\.json/)).toBeTruthy();
  });

  it("names a refused full-access key and an unreadable version", async () => {
    window.location.hash = "#/status";
    const gated: Status = {
      ...status,
      settings: { ...status.settings, dry_run: false },
      key: { present: true, permissions: ["all"], error: null },
      immich: { ...status.immich, version: null },
      version_check: { ...status.version_check, in_range: false, merge_allowed: false },
    };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 200, json: () => Promise.resolve(gated) }));
    render(<App />);
    await waitFor(() => expect(screen.getByText("Merge refused")).toBeTruthy());
    expect(screen.getByText(/version could not be read/)).toBeTruthy();
  });

  const settingsGated = (allowWrites: boolean, adminPermissions: string[]): Status => ({
    ...status,
    settings: { ...status.settings, allow_immich_config_writes: allowWrites },
    immich: { ...status.immich, version: "9.9.9" },
    admin_key: { present: true, permissions: adminPermissions, error: null },
    modes: { ...status.modes, settings_readable: true, settings_writable: false },
    version_check: { ...status.version_check, in_range: false, merge_allowed: false },
  });

  it("names the version gate as the reason readable settings cannot be changed", async () => {
    window.location.hash = "#/status";
    const gated = settingsGated(true, ["adminConfig.read", "adminConfig.update"]);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 200, json: () => Promise.resolve(gated) }));
    render(<App />);
    await waitFor(() => expect(screen.getByText("Settings read-only")).toBeTruthy());
    expect(screen.getByText("Immich settings can be read, but changes are refused on this Immich version.")).toBeTruthy();
    const notes = screen.getAllByText(/Immich 9\.9\.9 is outside/);
    expect(notes.length).toBe(1);
    expect(notes[0].textContent).toBe(
      "Immich 9.9.9 is outside the range this release was tested on (3.4.2 to 4.0.0), so live merging and settings changes are refused. Set PEOPLEMERGE_ALLOW_UNTESTED_VERSION=true to lift this.",
    );
  });

  it("puts the writes toggle and the missing permission ahead of the version gate", async () => {
    window.location.hash = "#/status";
    const toggledOff = settingsGated(false, ["adminConfig.read", "adminConfig.update"]);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 200, json: () => Promise.resolve(toggledOff) }));
    render(<App />);
    await waitFor(() => expect(screen.getByText(/changes are turned off in this tool's settings/)).toBeTruthy());
    expect(screen.queryByText(/settings changes are refused/)).toBeNull();
    cleanup();
    const readOnlyKey = settingsGated(true, ["adminConfig.read"]);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 200, json: () => Promise.resolve(readOnlyKey) }));
    render(<App />);
    await waitFor(() => expect(screen.getByText("Immich settings can be read but not changed.")).toBeTruthy());
    expect(screen.queryByText(/settings changes are refused/)).toBeNull();
  });

  it("shows an error banner when the request fails", async () => {
    window.location.hash = "#/status";
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 502, json: () => Promise.resolve({}) }));
    render(<App />);
    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("HTTP 502"));
  });
});

describe("Routing", () => {
  it("maps hashes to pages and defaults to the workbench", () => {
    expect(pageFromHash("")).toBe("workbench");
    expect(pageFromHash("#/")).toBe("workbench");
    expect(pageFromHash("#/?anchor=abc")).toBe("workbench");
    expect(pageFromHash("#/status")).toBe("status");
    expect(pageFromHash("#/settings")).toBe("settings");
    expect(pageFromHash("#/orientation")).toBe("orientation");
  });

  it("shows the Orientation tab, with the setting an unconfigured queue names", async () => {
    window.location.hash = "#/orientation";
    vi.stubGlobal("ResizeObserver", IdleObserver);
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) =>
        Promise.resolve(
          url.startsWith("/api/orientation/")
            ? { ok: false, status: 503, text: () => Promise.resolve('{"detail":"PEOPLEMERGE_DATABASE_URL is not set"}') }
            : { ok: true, status: 200, json: () => Promise.resolve(status) },
        ),
      ),
    );
    render(<App />);
    expect(screen.getByRole("link", { name: "Orientation" }).getAttribute("aria-current")).toBe("page");
    await waitFor(() => expect(screen.getByTestId("suspects-error").textContent).toContain("PEOPLEMERGE_DATABASE_URL is not set"));
  });

  it("shows the workbench at the root and applies the theme from the settings", async () => {
    const light = { ...status, settings: { ...status.settings, theme: "light" as const } };
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) =>
        Promise.resolve({
          ok: true,
          status: 200,
          json: () =>
            Promise.resolve(
              url === "/api/store"
                ? { state: "unconfigured", error: "No face source", faces: 0, people: 0, named_people: 0, loose_faces: 0, dimension: 0, assignment_generation: 0, expected_faces: null }
                : light,
            ),
        }),
      ),
    );
    render(<App />);
    await waitFor(() => expect(screen.getByText("The face store is not configured")).toBeTruthy());
    expect(screen.getByText("No face source")).toBeTruthy();
    await waitFor(() => expect(document.documentElement.classList.contains("dark")).toBe(false));
  });

  it("follows a popstate that changes the page", async () => {
    window.location.hash = "#/status";
    const unconfigured = { state: "unconfigured", error: "No face source", faces: 0, people: 0, named_people: 0, loose_faces: 0, dimension: 0, assignment_generation: 0, expected_faces: null };
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) =>
        Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(url === "/api/store" ? unconfigured : status) }),
      ),
    );
    render(<App />);
    expect(screen.getByRole("link", { name: "Status" }).getAttribute("aria-current")).toBe("page");
    act(() => {
      window.history.replaceState(null, "", "#/");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    expect(screen.getByRole("link", { name: "Workbench" }).getAttribute("aria-current")).toBe("page");
    await waitFor(() => expect(screen.getByText("The face store is not configured")).toBeTruthy());
  });
});
