import { expect, test, type Page } from "@playwright/test";
import { BASE, LARGE, OUT } from "./env";
import { cards, openWorkbench, people, pickAnchor } from "./helpers";

const THUMB = 16;

interface Track {
  left: number;
  width: number;
  y: number;
  min: number;
  max: number;
}

async function track(page: Page): Promise<Track> {
  const slider = page.locator("#distance-slider");
  const box = await slider.boundingBox();
  if (box === null) throw new Error("slider is not visible");
  const min = Number(await slider.getAttribute("min"));
  const max = Number(await slider.getAttribute("max"));
  return { left: box.x, width: box.width, y: box.y + box.height / 2, min, max };
}

const thumbX = (t: Track, value: number) => t.left + THUMB / 2 + ((value - t.min) / (t.max - t.min)) * (t.width - THUMB);

async function currentValue(page: Page): Promise<number> {
  return Number(await page.locator("#distance-slider").inputValue());
}

test("dragging the slider issues no candidate request and never empties the grid", async ({ page }) => {
  const anchor = await pickAnchor();
  let candidateRequests = 0;
  page.on("request", (request) => {
    if (request.url().includes("/api/candidates")) candidateRequests += 1;
  });
  await openWorkbench(page, BASE, anchor);
  expect(candidateRequests).toBe(1);

  await page.evaluate(() => {
    const samples = { min: Number.POSITIVE_INFINITY, emptyPanels: 0, count: 0 };
    (window as unknown as { __samples: typeof samples }).__samples = samples;
    const sample = () => {
      const visible = document.querySelectorAll('[role="gridcell"][data-index]').length;
      samples.min = Math.min(samples.min, visible);
      samples.count += 1;
      if (document.querySelector('[data-testid="filtered-away"], [data-testid="empty"]')) samples.emptyPanels += 1;
    };
    new MutationObserver(sample).observe(document.body, { childList: true, subtree: true, characterData: true });
    setInterval(sample, 5);
    sample();
  });

  const t = await track(page);
  const start = await currentValue(page);
  await page.mouse.move(thumbX(t, start), t.y);
  await page.mouse.down();
  const upper = Math.min(t.max, start + 0.15);
  const lower = Math.max(start - 0.08, t.min);
  for (const value of [upper, lower, upper, start]) {
    const from = await currentValue(page);
    for (let step = 1; step <= 12; step += 1) {
      await page.mouse.move(thumbX(t, from + ((value - from) * step) / 12), t.y);
    }
  }
  await page.mouse.up();

  const samples = await page.evaluate(() => (window as unknown as { __samples: { min: number; emptyPanels: number; count: number } }).__samples);
  expect(samples.count).toBeGreaterThan(5);
  expect(samples.min).toBeGreaterThan(0);
  expect(samples.emptyPanels).toBe(0);
  expect(candidateRequests).toBe(1);
});

test("a delayed response for an earlier anchor never overwrites a later anchor", async ({ page }) => {
  const [first, second] = await people(BASE, 20).then((list) => list.map((person) => person.id));
  let release: (() => void) | undefined;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/api/candidates?anchor=**", async (route) => {
    if (route.request().url().includes(`anchor=${first}`)) await gate;
    await route.continue().catch(() => undefined);
  });
  await page.goto(`${BASE}/#/?anchor=${first}`);
  await page.waitForTimeout(300);
  await page.evaluate((id) => {
    window.location.hash = `#/?anchor=${id}`;
  }, second);
  await expect(page.locator("[data-anchor]")).toHaveAttribute("data-anchor", second);
  await cards(page).first().waitFor();
  const before = await cards(page).first().getAttribute("aria-label");
  release?.();
  await page.waitForTimeout(1200);
  await expect(page.locator("[data-anchor]")).toHaveAttribute("data-anchor", second);
  expect(await cards(page).first().getAttribute("aria-label")).toBe(before);
});

test("keyboard navigation, range selection, and band selection work without a pointer", async ({ page }) => {
  await openWorkbench(page, BASE, await pickAnchor());
  const selected = page.getByTestId("selected-count");
  const focusedIndex = () => page.evaluate(() => document.activeElement?.getAttribute("data-index") ?? null);

  for (let presses = 0; presses < 40 && (await focusedIndex()) === null; presses += 1) await page.keyboard.press("Tab");
  expect(await focusedIndex()).toBe("0");
  await page.keyboard.press("ArrowRight");
  expect(await focusedIndex()).toBe("1");
  await page.keyboard.press("ArrowLeft");
  const columns = Number(await page.getByRole("grid", { name: "Candidates" }).getAttribute("aria-colcount"));
  await page.keyboard.press("ArrowDown");
  expect(Number(await focusedIndex())).toBeGreaterThanOrEqual(1);
  await page.keyboard.press("ArrowUp");
  expect(await focusedIndex()).toBe("0");
  expect(columns).toBeGreaterThan(1);

  await page.keyboard.press("Space");
  await expect(selected).toHaveText("1 selected");
  await page.keyboard.press("Space");
  await expect(selected).toHaveText("0 selected");

  await page.keyboard.press("Shift+ArrowRight");
  await page.keyboard.press("Shift+ArrowRight");
  await expect(selected).toHaveText("3 selected");
  await page.keyboard.press("Escape");
  await expect(selected).toHaveText("0 selected");

  await page.keyboard.press("ArrowLeft");
  await page.keyboard.press("ArrowLeft");
  expect(await focusedIndex()).toBe("0");
  await page.keyboard.press("a");
  const band = await page.locator('[role="row"] h3').first().textContent();
  const count = Number(/\((\d+)\)/.exec(band ?? "")?.[1]);
  await expect(selected).toHaveText(`${count} selected`);

  await page.keyboard.press("x");
  await expect(cards(page).first()).toHaveAttribute("aria-pressed", "false");
  await page.keyboard.press("Space");
  await expect(cards(page).first()).toHaveAttribute("aria-pressed", "false");
  await page.keyboard.press("x");

  await page.keyboard.press("Enter");
  await expect(page.getByTestId("lightbox")).toBeVisible();
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("z");
  await expect(page.getByTestId("lightbox-photo")).toHaveAttribute("data-zoomed", "false");
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("lightbox")).toBeHidden();
  await page.keyboard.press("?");
  await expect(page.getByRole("dialog", { name: "Keyboard shortcuts" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toBeHidden();
});

test("moving the pointer from a card to the inspector leaves the inspector unchanged", async ({ page }) => {
  await openWorkbench(page, BASE, await pickAnchor());
  const inspector = page.getByTestId("inspector");
  const centre = async (index: number) => {
    const box = await page.locator(`[data-index="${index}"]`).boundingBox();
    if (box === null) throw new Error(`card ${index} is not visible`);
    return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
  };
  const target = await centre(3);
  await page.mouse.move(target.x, target.y);
  await page.waitForTimeout(450);
  const shown = await inspector.getAttribute("data-candidate");
  const first = await page.locator('[data-index="0"]').getAttribute("aria-label");
  expect(shown).not.toBeNull();
  expect(first).not.toBeNull();

  const other = await centre(5);
  await page.mouse.move(other.x, other.y);
  const panel = await page.getByTestId("inspector-panel").boundingBox();
  if (panel === null) throw new Error("inspector is not visible");
  await page.waitForTimeout(80);
  await page.mouse.move(panel.x + panel.width / 2, panel.y + 200, { steps: 6 });
  await page.waitForTimeout(600);
  expect(await inspector.getAttribute("data-candidate")).toBe(shown);

  const again = await centre(5);
  await page.mouse.move(again.x, again.y);
  await page.waitForTimeout(450);
  expect(await inspector.getAttribute("data-candidate")).not.toBe(shown);
});

test.describe("scale", () => {
  test.skip(LARGE === "", "needs the large stub");

  // No anchor in the synthetic corpus has 10,000 candidates, so the real answer is repeated under new ids.
  async function amplify(page: Page, copies: number): Promise<number> {
    let total = 0;
    await page.route("**/api/candidates?anchor=**", async (route) => {
      const response = await route.fetch();
      const body = (await response.json()) as { candidates: { id: string; best_distance: number }[] };
      const base = body.candidates;
      body.candidates = Array.from({ length: copies }, (_, copy) => base.map((candidate) => ({ ...candidate, id: `${candidate.id}-copy${copy}` }))).flat();
      total = body.candidates.length;
      await route.fulfill({ response, json: body });
    });
    return new Promise((resolve) => {
      const check = setInterval(() => {
        if (total > 0) {
          clearInterval(check);
          resolve(total);
        }
      }, 50);
    });
  }

  test("the slider responds in under 50 ms on more than 10,000 candidates, and a trace records a drag", async ({ page, browser }) => {
    test.setTimeout(600_000);
    const anchor = await pickAnchor(LARGE, 4000);
    const pending = amplify(page, 4);
    await openWorkbench(page, LARGE, anchor);
    const total = await pending;
    expect(total).toBeGreaterThanOrEqual(10_000);
    await expect(page.getByTestId("candidate-count")).toContainText("candidates");

    const timings = await page.evaluate(async () => {
      const slider = document.querySelector<HTMLInputElement>("#distance-slider");
      if (slider === null) throw new Error("no slider");
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
      if (setter === undefined) throw new Error("no value setter");
      const min = Number(slider.min);
      const max = Number(slider.max);
      const commit: number[] = [];
      const frame: number[] = [];
      for (let step = 0; step < 60; step += 1) {
        const fraction = step % 2 === 0 ? 0.35 + (step % 7) * 0.05 : 0.9 - (step % 5) * 0.05;
        const value = (min + (max - min) * fraction).toFixed(2);
        const before = performance.now();
        setter.call(slider, value);
        slider.dispatchEvent(new Event("input", { bubbles: true }));
        commit.push(performance.now() - before);
        await new Promise<void>((resolve) => requestAnimationFrame(() => setTimeout(resolve, 0)));
        frame.push(performance.now() - before);
      }
      return { commit, frame };
    });
    const percentile = (values: number[], p: number) => [...values].sort((a, b) => a - b)[Math.min(values.length - 1, Math.floor(values.length * p))];
    const report = {
      candidates: total,
      commitMedian: percentile(timings.commit, 0.5),
      commitP95: percentile(timings.commit, 0.95),
      frameMedian: percentile(timings.frame, 0.5),
      frameP95: percentile(timings.frame, 0.95),
      frameMax: Math.max(...timings.frame),
    };
    console.log(`SLIDER LATENCY ${JSON.stringify(report)}`);
    expect(report.frameP95).toBeLessThan(50);

    const context = await browser.newContext({ viewport: { width: 1920, height: 1080 } });
    await context.tracing.start({ screenshots: true, snapshots: true });
    const traced = await context.newPage();
    const tracedTotal = amplify(traced, 4);
    await openWorkbench(traced, LARGE, anchor);
    await tracedTotal;
    const t = await track(traced);
    const start = await currentValue(traced);
    await traced.mouse.move(thumbX(t, start), t.y);
    await traced.mouse.down();
    for (let step = 1; step <= 40; step += 1) {
      await traced.mouse.move(thumbX(t, start + ((t.max - start) * step) / 40), t.y);
    }
    for (let step = 1; step <= 40; step += 1) {
      await traced.mouse.move(thumbX(t, t.max - ((t.max - t.min) * 0.6 * step) / 40), t.y);
    }
    await traced.mouse.up();
    await context.tracing.stop({ path: `${OUT}/slider-drag-trace.zip` });
    await context.close();
  });
});
