import { test, type Page } from "@playwright/test";
import { BASE, LARGE, OUT, SMALL } from "./env";
import { cards, openBrowser, personCards, pickAnchor, useTheme } from "./helpers";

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
});

async function settle(page: Page): Promise<void> {
  await page.waitForLoadState("networkidle");
  await page
    .waitForFunction(() => [...document.images].every((image) => image.complete), undefined, { timeout: 20_000 })
    .catch(() => undefined);
  await page.waitForTimeout(250);
}

const shot = async (page: Page, size: string, theme: string, state: string) =>
  page.screenshot({ path: `${OUT}/${size}/${theme}/${state}.png`, fullPage: false });

async function setSlider(page: Page, fraction: number): Promise<void> {
  await page.locator("#distance-slider").evaluate((element, f) => {
    const input = element as HTMLInputElement;
    const value = (Number(input.min) + (Number(input.max) - Number(input.min)) * f).toFixed(2);
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }, fraction);
  await page.waitForTimeout(150);
}

test.beforeEach(() => {
  test.skip(LARGE === "", "the screenshots need the large corpus");
});

for (const size of sizes) {
  for (const theme of themes) {
    test(`screenshots ${size.name} ${theme}`, async ({ page }) => {
      test.setTimeout(600_000);
      await page.setViewportSize({ width: size.width, height: size.height });
      await useTheme(page, theme);
      const failed: string[] = [];
      page.on("response", (response) => {
        if (response.status() >= 400 && response.url().includes("/img/")) failed.push(`${response.status()} ${response.url()}`);
      });
      const take = (state: string) => shot(page, size.name, theme, state);

      // Startup states come from interception, because the stub is ready before a page can load.
      await page.route("**/api/store", (route) => route.fulfill({ json: storeBody("loading", null) }));
      await page.goto(`${SMALL}/#/`);
      await page.getByTestId("store-panel").waitFor();
      await settle(page);
      await take("01-startup-indexing");
      await page.unroute("**/api/store");

      await page.route("**/api/store", (route) => route.fulfill({ json: storeBody("unconfigured", "No face source is wired into this build.") }));
      await page.goto(`${SMALL}/#/`);
      await page.getByText("The face store is not configured").waitFor();
      await settle(page);
      await take("02-unconfigured");
      await page.unroute("**/api/store");

      await page.route("**/api/store", (route) => route.fulfill({ json: storeBody("error", "Could not connect to the database: connection refused") }));
      await page.goto(`${SMALL}/#/`);
      await page.getByText("Loading the face store failed").waitFor();
      await settle(page);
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
        await settle(page);
        await take(`04-people-browser-${name}`);
      }
      await page.getByRole("radio", { name: "Medium cards" }).click();
      await personCards(page).nth(1).focus();
      await settle(page);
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
      await settle(page);

      await take("06-populated-grid");
      await page.getByLabel("Sort").selectOption("matching");
      await settle(page);
      await take("06-sort-matching");
      await page.getByLabel("Sort").selectOption("companions");
      await settle(page);
      await take("06-sort-companions");
      await page.getByLabel("Sort").selectOption("distance");
      await settle(page);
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
      await settle(page);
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
      await settle(page);
      await take("14-empty");
      await page.unroute("**/api/candidates?anchor=**");

      await page.route("**/api/candidates?anchor=**", (route) => route.fulfill({ status: 500, body: "boom" }));
      await page.reload();
      await page.getByTestId("candidates-error").waitFor();
      await settle(page);
      await take("15-candidates-error");
      await page.unroute("**/api/candidates?anchor=**");

      await page.route("**/api/store", (route) => route.fulfill({ json: storeBody("cancelled", null) }));
      await page.goto(`${SMALL}/#/`);
      await page.getByText("Loading was cancelled").waitFor();
      await settle(page);
      await take("18-store-cancelled");
      await page.unroute("**/api/store");

      await page.goto(`${SMALL}/#/status`);
      await page.getByText("Immich", { exact: true }).first().waitFor();
      await settle(page);
      await take("16-status");
      await page.goto(`${SMALL}/#/settings`);
      await page.getByRole("heading", { name: "Queue status" }).waitFor();
      await settle(page);
      await take("17-settings");
      console.log(`IMG FAILURES ${failed.length} ${failed.slice(0, 3).join(" | ")}`);
    });
  }
}
