import { defineConfig } from "@playwright/test";

const out = process.env.E2E_OUT ?? "test-results";

export default defineConfig({
  testDir: "e2e",
  testMatch: "**/*.e2e.ts",
  outputDir: `${out}/artifacts`,
  globalSetup: "./e2e/global-setup.ts",
  // One worker, because the timing assertions compete with every other test for the same CPU.
  workers: 1,
  fullyParallel: false,
  retries: 0,
  timeout: 180_000,
  reporter: [["list"]],
  use: {
    viewport: { width: 1920, height: 1080 },
    deviceScaleFactor: 1,
    actionTimeout: 15_000,
    launchOptions: { args: ["--no-sandbox"] },
  },
});
