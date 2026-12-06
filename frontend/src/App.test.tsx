import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "./App";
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
  vi.unstubAllGlobals();
});

describe("Status page", () => {
  it("renders cards from the status endpoint", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 200, json: () => Promise.resolve(status) }));
    render(<App />);
    await waitFor(() => expect(screen.getByText("3.4.2")).toBeTruthy());
    expect(screen.getByText("person.merge")).toBeTruthy();
    expect(screen.getByText("1,234,567")).toBeTruthy();
    expect(screen.getByText("asset_face.personGroupId")).toBeTruthy();
    expect(screen.getByText("Settings unavailable")).toBeTruthy();
    expect(screen.getAllByText("Dry-run").length).toBeGreaterThan(0);
  });

  it("shows an error banner when the request fails", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 502, json: () => Promise.resolve({}) }));
    render(<App />);
    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("HTTP 502"));
  });
});
