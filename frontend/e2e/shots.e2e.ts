import { expect, test, type Page } from "@playwright/test";
import { BASE, LARGE, OUT, SMALL } from "./env";
import { candidatesOf, cards, openBrowser, openOrientation, orientationAsset, personCards, pickAnchor, revealAndSelect, setSlider, suspectCard, useTheme } from "./helpers";

const sizes = [
  { name: "1280x720", width: 1280, height: 720 },
  { name: "1920x1080", width: 1920, height: 1080 },
  { name: "2560x1440", width: 2560, height: 1440 },
];
const themes = ["dark", "light"] as const;

const storeBody = (state: string, error: string | null) => ({
  state,
  error,
  faces: 0,
  people: 0,
  named_people: 0,
  loose_faces: 0,
  dimension: 0,
  assignment_generation: 0,
  expected_faces: null,
});

async function settle(page: Page, problems: string[]): Promise<void> {
  await page.waitForLoadState("networkidle");
  await page
    .waitForFunction(() => [...document.images].every((image) => image.complete), undefined, { timeout: 20_000 })
    .catch(() => {
      problems.push(`images still loading after 20 s at ${page.url()}`);
    });
  await page.waitForTimeout(250);
}

const shot = async (page: Page, size: string, theme: string, state: string) =>
  page.screenshot({ path: `${OUT}/${size}/${theme}/${state}.png`, fullPage: false });

// Watches the images a page loads, and records each that fails.
function watchImages(page: Page): string[] {
  const problems: string[] = [];
  page.on("response", (response) => {
    if (response.status() >= 400 && (response.url().includes("/img/") || response.request().resourceType() === "image")) {
      problems.push(`${response.status()} ${response.url()}`);
    }
  });
  page.on("requestfailed", (request) => {
    const reason = request.failure()?.errorText ?? "failed";
    if (reason !== "net::ERR_ABORTED" && (request.url().includes("/img/") || request.resourceType() === "image")) {
      problems.push(`${reason} ${request.url()}`);
    }
  });
  return problems;
}

for (const size of sizes) {
  for (const theme of themes) {
    test(`screenshots ${size.name} ${theme}`, async ({ page }) => {
      test.skip(LARGE === "", "the screenshots need the large corpus");
      test.setTimeout(600_000);
      await page.setViewportSize({ width: size.width, height: size.height });
      const appMode = { live: false };
      await useTheme(page, theme, appMode);
      const problems = watchImages(page);
      const take = (state: string) => shot(page, size.name, theme, state);

      // Startup states come from interception, because the stub is ready before a page can load.
      await page.route("**/api/store", (route) => route.fulfill({ json: storeBody("loading", null) }));
      await page.goto(`${SMALL}/#/`);
      await page.getByTestId("store-panel").waitFor();
      await settle(page, problems);
      await take("01-startup-indexing");
      await page.unroute("**/api/store");

      await page.route("**/api/store", (route) => route.fulfill({ json: storeBody("unconfigured", "No face source is wired into this build.") }));
      await page.goto(`${SMALL}/#/`);
      await page.getByText("The face store is not configured").waitFor();
      await settle(page, problems);
      await take("02-unconfigured");
      await page.unroute("**/api/store");

      await page.route("**/api/store", (route) => route.fulfill({ json: storeBody("error", "Could not connect to the database: connection refused") }));
      await page.goto(`${SMALL}/#/`);
      await page.getByText("Loading the face store failed").waitFor();
      await settle(page, problems);
      await take("03-store-error");
      await page.unroute("**/api/store");

      const anchor = await pickAnchor(BASE, 400);
      await openBrowser(page, BASE);
      for (const [label, name] of [
        ["Small cards", "small"],
        ["Medium cards", "medium"],
        ["Large cards", "large"],
      ] as const) {
        await page.getByRole("radio", { name: label }).click();
        await settle(page, problems);
        await take(`04-people-browser-${name}`);
      }
      await page.getByRole("radio", { name: "Medium cards" }).click();
      await personCards(page).nth(1).focus();
      await settle(page, problems);
      await take("04-people-card-actions");

      await page.route("**/api/candidates?anchor=**", async (route) => {
        await new Promise((resolve) => setTimeout(resolve, 2500));
        await route.continue().catch(() => undefined);
      });
      await page.goto(`${BASE}/#/?anchor=${anchor}&mode=add`);
      await page.getByTestId("candidates-busy").waitFor();
      await take("05-busy-search");
      await page.unroute("**/api/candidates?anchor=**");
      await cards(page).first().waitFor();
      await settle(page, problems);

      await take("06-populated-grid");
      await page.getByLabel("Sort").selectOption("matching");
      await settle(page, problems);
      await take("06-sort-matching");
      await page.getByLabel("Sort").selectOption("companions");
      await settle(page, problems);
      await take("06-sort-companions");
      await page.getByLabel("Sort").selectOption("distance");
      await settle(page, problems);
      for (const [index, fraction] of [0.25, 0.5, 1].entries()) {
        await setSlider(page, fraction);
        await take(`07-slider-${index + 1}`);
      }
      await setSlider(page, 0.5);

      await page.locator('[data-index="2"]').click();
      await page.waitForTimeout(600);
      await take("08-inspector-focused");

      await page.keyboard.press("Enter");
      await page.getByTestId("lightbox").waitFor();
      await page.waitForTimeout(900);
      await take("09-lightbox-zoomed");
      await page.keyboard.press("z");
      await page.waitForTimeout(500);
      await take("10-lightbox-whole-photo");
      await page.keyboard.press("Escape");

      await page.locator('[data-index="4"]').click({ modifiers: ["Shift"] });
      await page.keyboard.press("a");
      await page.keyboard.press("x");
      await page.waitForTimeout(300);
      await take("11-selection-and-band");

      await page.keyboard.press("?");
      await page.getByRole("dialog", { name: "Keyboard shortcuts" }).waitFor();
      await take("12-shortcut-help");
      await page.keyboard.press("Escape");

      await page.getByRole("button", { name: "Change person" }).click();
      await personCards(page).first().waitFor();
      await settle(page, problems);
      await take("13-change-person-browser");

      await page.route("**/api/candidates?anchor=**", async (route) => {
        const response = await route.fetch();
        const body = (await response.json()) as { candidates: unknown[] };
        body.candidates = [];
        await route.fulfill({ response, json: body });
      });
      await page.goto(`${BASE}/#/?anchor=${anchor}&mode=add`);
      await page.reload();
      await page.getByTestId("empty").waitFor();
      await settle(page, problems);
      await take("14-empty");
      await page.unroute("**/api/candidates?anchor=**");

      await page.route("**/api/candidates?anchor=**", (route) => route.fulfill({ status: 500, body: "boom" }));
      await page.reload();
      await page.getByTestId("candidates-error").waitFor();
      await settle(page, problems);
      await take("15-candidates-error");
      await page.unroute("**/api/candidates?anchor=**");

      // The merge flow.
      // A real dry run gives the simulated report and banner.
      // The live pieces are served from fabricated state documents built from real candidate ids, since a live run would change the shared library.
      await page.goto(`${BASE}/#/?anchor=${anchor}&mode=add`);
      await page.reload();
      await cards(page).first().waitFor();
      await setSlider(page, 1);
      const dialog = page.getByTestId("merge-dialog");
      await page.locator('[data-index="2"]').click();
      await page.keyboard.press("a");
      await page.keyboard.press("m");
      await dialog.waitFor();
      await settle(page, problems);
      await take("19-merge-confirm-dry");
      await dialog.getByRole("button", { name: "Simulate merge" }).click();
      await page.getByTestId("merge-headline").waitFor();
      await settle(page, problems);
      await take("20-merge-report-simulated");
      // Closing the report refreshes the store and searches again, and the shots wait for that new result.
      const searched = page.waitForResponse((response) => response.url().includes("/api/candidates"), { timeout: 60_000 });
      await page.getByRole("button", { name: "Close" }).click();
      await page.getByTestId("merge-banner").waitFor();
      await searched;
      await settle(page, problems);
      await take("21-merge-banner-simulated");
      // The new result starts the slider over.
      await setSlider(page, 1);

      // A selection with every warning kind, and a status that reads live so the confirmation is the live one.
      const all = await candidatesOf(BASE, anchor);
      const people = all.filter((candidate) => candidate.kind === "person");
      const pick = [
        ...people.filter((candidate) => candidate.co_occurrence > 0).slice(0, 3),
        ...people.filter((candidate) => candidate.name !== null && candidate.name !== "").slice(0, 3),
        ...people.filter((candidate) => candidate.is_hidden).slice(0, 2),
        ...people.slice(0, 24),
        ...all.filter((candidate) => candidate.kind === "face").slice(0, 3),
      ];
      const chosen = [...new Map(pick.map((candidate) => [candidate.id, candidate])).values()];
      await page.keyboard.press("Escape");
      for (const candidate of chosen) await revealAndSelect(page, candidate.id);
      appMode.live = true;
      await page.waitForResponse((response) => response.url().includes("/api/status"), { timeout: 20_000 });
      await page.keyboard.press("m");
      await dialog.waitFor();
      await settle(page, problems);
      await take("22-merge-confirm-live-warnings");

      const chosenPeople = chosen.filter((candidate) => candidate.kind === "person");
      const chosenFaces = chosen.filter((candidate) => candidate.kind === "face");
      const stamp = new Date().toISOString();
      const run = (extra: Record<string, unknown>) => ({
        run_id: "9001",
        journal_id: 9001,
        state: "running",
        mode: "live",
        outcome: null,
        anchor_id: anchor,
        totals: { people: chosenPeople.length, faces: chosenFaces.length },
        done: { people_merged: 0, faces_assigned: 0 },
        chunk: { index: 1, count: 1 },
        merged: [],
        failed: [],
        not_attempted: [],
        error: null,
        started_at: stamp,
        finished_at: null,
        ...extra,
      });
      const person = (candidate: { id: string }) => ({ id: candidate.id, kind: "person" });
      const merged = chosenPeople.slice(0, 14).map(person);
      const mid = run({ done: { people_merged: merged.length, faces_assigned: 0 }, merged });
      const partial = run({
        state: "done",
        outcome: "partial",
        done: { people_merged: merged.length, faces_assigned: 0 },
        chunk: { index: 1, count: 1 },
        merged,
        failed: [{ ...person(chosenPeople[14]), error: "Immich did not merge this person" }],
        not_attempted: [
          ...chosenPeople.slice(15).map((candidate) => ({ ...person(candidate), reason: "earlier_failure" })),
          ...chosenFaces.map((candidate) => ({ id: candidate.id, kind: "face", reason: "earlier_failure" })),
        ],
        finished_at: stamp,
      });
      let finished = false;
      await page.route("**/api/merge", (route) => (route.request().method() === "POST" ? route.fulfill({ status: 202, json: mid }) : route.continue()));
      await page.route("**/api/merge/9001", (route) => route.fulfill({ json: finished ? partial : mid }));
      await dialog.getByRole("button", { name: /^Merge \d+ people/ }).click();
      await page.getByTestId("merge-progress-bar").waitFor();
      await settle(page, problems);
      await take("23-merge-progress");
      finished = true;
      await page.getByTestId("merge-headline").waitFor();
      await settle(page, problems);
      await take("24-merge-report-partial");
      const searchedAgain = page.waitForResponse((response) => response.url().includes("/api/candidates"), { timeout: 60_000 });
      await page.getByRole("button", { name: "Close" }).click();
      await page.getByTestId("merge-banner").waitFor();
      await searchedAgain;
      await settle(page, problems);
      await take("25-merge-banner-partial");
      await page.unroute("**/api/merge");
      await page.unroute("**/api/merge/9001");
      appMode.live = false;

      await page.goto(`${BASE}/#/status`);
      await page.reload();
      await page.getByTestId("recent-merges").waitFor();
      await settle(page, problems);
      await take("26-status-recent-merges");

      await page.route("**/api/store", (route) => route.fulfill({ json: storeBody("cancelled", null) }));
      await page.goto(`${SMALL}/#/`);
      await page.getByText("Loading was cancelled").waitFor();
      await settle(page, problems);
      await take("18-store-cancelled");
      await page.unroute("**/api/store");

      await page.goto(`${SMALL}/#/status`);
      await page.getByText("Immich", { exact: true }).first().waitFor();
      await settle(page, problems);
      await take("16-status");
      await page.goto(`${SMALL}/#/settings`);
      await page.getByRole("heading", { name: "Queue status" }).waitFor();
      await settle(page, problems);
      await take("17-settings");
      expect(problems, "image problems during the run").toEqual([]);
    });
  }
}

// The Orientation tab's photos live in the small stub, but these shots still skip without the large corpus, as run.sh's --no-large says.
// They run after orientation.e2e.ts, so the grid shows what its source actions queued.
// They pick and accept turns in the page only, and their one import rejects every row, so the queue is left as it was.
for (const size of sizes) {
  for (const theme of themes) {
    test(`orientation screenshots ${size.name} ${theme}`, async ({ page }) => {
      test.skip(LARGE === "", "run.sh skips every screenshot without the large corpus");
      test.setTimeout(300_000);
      await page.setViewportSize({ width: size.width, height: size.height });
      await useTheme(page, theme);
      const problems = watchImages(page);
      const take = (state: string) => shot(page, size.name, theme, state);

      await openOrientation(page, SMALL);
      await suspectCard(page, 1).focus();
      await page.keyboard.press("2");
      await page.keyboard.press("Enter");
      await suspectCard(page, 2).focus();
      await page.keyboard.press("3");
      await suspectCard(page, 3).focus();
      await settle(page, problems);
      await take("27-orientation-grid");

      await page.getByRole("radiogroup", { name: "Status" }).getByRole("radio", { name: /^All/ }).click();
      await suspectCard(page, 8).waitFor();
      await settle(page, problems);
      await take("28-orientation-all-statuses");
      await page.getByRole("radiogroup", { name: "Status" }).getByRole("radio", { name: /^Pending/ }).click();

      await page.getByRole("button", { name: "Smart search" }).click();
      await page.getByRole("dialog", { name: "Smart search" }).waitFor();
      await take("29-orientation-search");
      await page.keyboard.press("Escape");

      await page.getByRole("button", { name: "Import CSV" }).click();
      const importer = page.getByRole("dialog", { name: "Import proposals" });
      await importer.getByRole("textbox", { name: "CSV" }).fill(["asset_id,turn,confidence", "not-an-id,90,", `${orientationAsset(15)},90,0.5`].join("\n"));
      await importer.getByRole("button", { name: "Import" }).click();
      await importer.getByTestId("import-summary").waitFor();
      await take("30-orientation-import-result");
      await importer.getByRole("button", { name: "Close" }).click();

      await suspectCard(page, 1).focus();
      await page.keyboard.press("?");
      await page.getByRole("dialog", { name: "Keyboard shortcuts" }).waitFor();
      await take("31-orientation-shortcut-help");
      await page.keyboard.press("Escape");

      await page.route("**/api/orientation/suspects?**", (route) =>
        route.fulfill({ json: { total: 0, counts: { source: { duplicates: 0, import: 0, search: 0, flag: 0 }, status: { pending: 0, dismissed: 0, fixed: 0, "partner fixed": 0 } }, suspects: [] } }),
      );
      await page.getByRole("button", { name: "Refresh" }).click();
      await page.getByTestId("suspects-empty").waitFor();
      await take("32-orientation-empty");
      await page.unroute("**/api/orientation/suspects?**");

      await page.route("**/api/orientation/suspects?**", (route) => route.fulfill({ status: 503, json: { detail: "PEOPLEMERGE_DATABASE_URL is not set" } }));
      await page.goto(`${SMALL}/#/status`);
      await page.goto(`${SMALL}/#/orientation`);
      await page.reload();
      await page.getByTestId("suspects-error").waitFor();
      await take("33-orientation-unconfigured");
      await page.unroute("**/api/orientation/suspects?**");
      expect(problems, "image problems during the run").toEqual([]);
    });
  }
}
