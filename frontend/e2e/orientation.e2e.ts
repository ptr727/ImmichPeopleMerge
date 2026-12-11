import { expect, test, type Page } from "@playwright/test";
import { SMALL } from "./env";
import { openOrientation, orientationAsset, suspectCard, suspectCards, suspectsOf } from "./helpers";

// The specs read the stub's synthetic Orientation photos, which tests/stub_server.py seeds and numbers.
// Each spec puts back what it changes, except the source actions, which run last and only add suspects.

const filter = (page: Page, group: "Source" | "Status" | "Faces", option: RegExp) =>
  page.getByRole("radiogroup", { name: group }).getByRole("radio", { name: option }).click();

const shownIds = (page: Page) => suspectCards(page).evaluateAll((cards) => cards.map((card) => card.getAttribute("data-asset-id")));

// The rotation an image of the card is drawn with, as the matrix the browser computed.
const tileTransform = (page: Page, n: number, key: number) =>
  suspectCard(page, n)
    .getByRole("button", { name: new RegExp(`key ${key}\\)$`) })
    .locator("img")
    .evaluate((image) => getComputedStyle(image).transform);

test.describe("Orientation tab", () => {
  test("shows the pending suspects in the route's order, with the counts and each proposed turn marked", async ({ page }) => {
    const expected = await suspectsOf(SMALL, { status: "pending" });
    await openOrientation(page, SMALL);
    await expect(page.getByTestId("suspect-count")).toHaveText(`${expected.total} suspects`);
    expect(await shownIds(page)).toEqual(expected.suspects.map((suspect) => suspect.asset_id));
    const all = await suspectsOf(SMALL);
    await expect(page.getByRole("radiogroup", { name: "Source" }).getByRole("radio", { name: /^All/ })).toHaveText(`All ${all.total}`);

    // Photo 1 is imported with a proposed quarter turn, and photo 4, found by the smart search, has none.
    await expect(suspectCard(page, 1).getByTestId("proposed-mark")).toHaveCount(1);
    await expect(suspectCard(page, 1).getByRole("button", { name: "Turn 90° clockwise (key 2)" }).getByTestId("proposed-mark")).toBeVisible();
    await expect(suspectCard(page, 4).getByTestId("proposed-mark")).toHaveCount(0);
    await expect(suspectCard(page, 3)).toContainText("Edits: crop");
    await expect(suspectCard(page, 1).getByRole("link", { name: "Open in Immich" })).toHaveAttribute("href", new RegExp(`/photos/${orientationAsset(1)}$`));

    // Every tile draws the same edited preview, each turned by its own angle.
    const loaded = () =>
      suspectCard(page, 1)
        .locator("img")
        .evaluateAll((images) => images.map((image) => (image as HTMLImageElement).complete && (image as HTMLImageElement).naturalWidth > 0));
    await expect.poll(loaded, { timeout: 15_000 }).toEqual([true, true, true, true]);
    expect(await tileTransform(page, 1, 1)).toBe("matrix(1, 0, 0, 1, 0, 0)");
    expect(await tileTransform(page, 1, 3)).toMatch(/^matrix\(-1, [-0-9.e]+, [-0-9.e]+, -1, 0, 0\)$/);
  });

  test("filters by source, status, and face count", async ({ page }) => {
    await openOrientation(page, SMALL);
    // A filter change starts the new listing at its top, however far the grid was scrolled.
    // A smaller window than the default makes the pending queue taller than the grid.
    await page.setViewportSize({ width: 1280, height: 720 });
    const grid = page.getByTestId("suspect-grid");
    await grid.evaluate((element) => element.scrollTo(0, element.scrollHeight));
    await expect.poll(() => grid.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
    await filter(page, "Source", /^Search/);
    await expect.poll(() => grid.evaluate((element) => element.scrollTop)).toBe(0);
    const search = await suspectsOf(SMALL, { source: "search", status: "pending" });
    await expect(page.getByTestId("suspect-count")).toHaveText(`${search.total} ${search.total === 1 ? "suspect" : "suspects"}`);
    expect(await shownIds(page)).toEqual(search.suspects.map((suspect) => suspect.asset_id));

    await filter(page, "Source", /^All/);
    await filter(page, "Faces", /^None$/);
    const none = await suspectsOf(SMALL, { status: "pending", faces: "none" });
    await expect.poll(() => shownIds(page)).toEqual(none.suspects.map((suspect) => suspect.asset_id));
    expect(none.suspects.every((suspect) => suspect.face_count === 0)).toBe(true);
    await filter(page, "Faces", /^At most one$/);
    const atMostOne = await suspectsOf(SMALL, { status: "pending", faces: "at-most-one" });
    await expect.poll(() => shownIds(page)).toEqual(atMostOne.suspects.map((suspect) => suspect.asset_id));
    await filter(page, "Faces", /^Any$/);

    await filter(page, "Status", /^Dismissed/);
    await expect(suspectCard(page, 7)).toBeVisible();
    await expect(suspectCard(page, 7).getByRole("button", { name: "Restore" })).toBeEnabled();

    // Photo 8 has a fix, so it shows fixed, and its pair partner, photo 9, shows partner fixed.
    // Neither takes a turn.
    await filter(page, "Status", /^Fixed/);
    await expect(suspectCard(page, 8).getByTestId("suspect-status")).toHaveText("Fixed");
    await filter(page, "Status", /^Partner fixed/);
    const partner = suspectCard(page, 9);
    await expect(partner.getByTestId("suspect-status")).toHaveText("Partner fixed");
    await expect(partner.getByRole("button", { name: "Turn 90° clockwise (key 2)" })).toBeDisabled();
    await expect(partner.getByRole("button", { name: "Dismiss" })).toBeDisabled();
    await partner.focus();
    await page.keyboard.press("2");
    await expect(partner).toHaveAttribute("data-shown-turn", "0");
  });

  test("picks a turn with 2 to 4, resets with 1, and accepts or un-accepts with Enter", async ({ page }) => {
    await openOrientation(page, SMALL);
    const card = suspectCard(page, 2);
    await card.focus();
    await page.keyboard.press("Enter");
    await expect(page.getByTestId("orientation-note")).toHaveText("Pick a turn first, with 2, 3, or 4.");
    await expect(card).toHaveAttribute("data-accepted", "false");

    await page.keyboard.press("3");
    await expect(card).toHaveAttribute("data-shown-turn", "180");
    await expect(card.getByRole("button", { name: "Turn 180° clockwise (key 3)" })).toHaveAttribute("aria-pressed", "true");
    await page.keyboard.press("Enter");
    await expect(card).toHaveAttribute("data-accepted", "true");
    await expect(card.getByRole("button", { name: "Accepted 180°" })).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByTestId("accepted-count")).toHaveText("1 turn accepted");
    await page.keyboard.press("Enter");
    await expect(card).toHaveAttribute("data-accepted", "false");
    await expect(page.getByTestId("accepted-count")).toHaveText("0 turns accepted");

    // A new pick drops the acceptance, so an accepted turn is always the one the card shows.
    await page.keyboard.press("Enter");
    await page.keyboard.press("4");
    await expect(card).toHaveAttribute("data-shown-turn", "270");
    await expect(card).toHaveAttribute("data-accepted", "false");
    await page.keyboard.press("1");
    await expect(card).toHaveAttribute("data-shown-turn", "0");

    // A click on a tile picks it too, and the card keeps the keyboard.
    await card.getByRole("button", { name: "Turn 90° clockwise (key 2)" }).click();
    await expect(card).toHaveAttribute("data-shown-turn", "90");
    await page.keyboard.press("Enter");
    await expect(card).toHaveAttribute("data-accepted", "true");

    // The accepted turns survive a visit to another tab, and the apply action says why it is not offered yet.
    await page.getByRole("link", { name: "Status" }).click();
    await page.getByRole("link", { name: "Orientation" }).click();
    await expect(suspectCard(page, 2)).toHaveAttribute("data-accepted", "true");
    await expect(page.getByRole("button", { name: "Apply 1 turn" })).toBeDisabled();
    await expect(page.getByText("Applying turns is not in this build yet.")).toBeVisible();
    await page.getByRole("button", { name: "Clear" }).click();
    await expect(page.getByTestId("accepted-count")).toHaveText("0 turns accepted");

    // Arrows move between cards.
    await suspectCard(page, 2).focus();
    await page.keyboard.press("ArrowLeft");
    await expect(suspectCard(page, 1)).toBeFocused();

    await page.keyboard.press("?");
    await expect(page.getByRole("dialog", { name: "Keyboard shortcuts" })).toContainText("Accept the picked turn, or un-accept an accepted one");
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog")).toHaveCount(0);
  });

  test("dismisses with D and restores from the dismissed filter", async ({ page }) => {
    await openOrientation(page, SMALL);
    const before = (await suspectsOf(SMALL, { status: "pending" })).total;
    const card = suspectCard(page, 5);
    await card.focus();
    await page.keyboard.press("3");
    await page.keyboard.press("Enter");
    await page.keyboard.press("d");
    await expect(page.getByTestId("orientation-note")).toHaveText("Dismissed. The dismissed filter can restore it.");
    await expect(card).toHaveCount(0);
    await expect(page.getByTestId("suspect-count")).toHaveText(`${before - 1} suspects`);
    await expect(page.getByTestId("accepted-count")).toHaveText("0 turns accepted");

    await filter(page, "Status", /^Dismissed/);
    await suspectCard(page, 5).focus();
    await page.keyboard.press("D");
    await expect(page.getByTestId("orientation-note")).toHaveText("Restored to pending.");
    await expect(suspectCard(page, 5)).toHaveCount(0);
    await filter(page, "Status", /^Pending/);
    await expect(page.getByTestId("suspect-count")).toHaveText(`${before} suspects`);
    await expect(suspectCard(page, 5)).toHaveAttribute("data-status", "pending");
  });

  test("the source actions queue what the scan, the smart search, and an import find", async ({ page }) => {
    await openOrientation(page, SMALL);

    await page.getByRole("button", { name: "Scan duplicates" }).click();
    await expect(page.getByTestId("source-note")).toHaveText(/^Duplicate scan: 1 pair, /);
    await filter(page, "Source", /^Duplicates/);
    // The scan links both copies of the pair and proposes a turn for each.
    await expect(suspectCard(page, 10).getByTestId("proposed-mark")).toHaveCount(1);
    await expect(suspectCard(page, 11).getByTestId("proposed-mark")).toHaveCount(1);
    await expect(suspectCard(page, 11)).toContainText("pair");

    await page.getByRole("button", { name: "Smart search" }).click();
    const search = page.getByRole("dialog", { name: "Smart search" });
    await search.getByRole("button", { name: "an upside-down photo" }).click();
    await expect(search.getByRole("textbox")).toHaveValue("an upside-down photo");
    await search.getByRole("spinbutton").fill("10");
    await search.getByRole("button", { name: "Search" }).click();
    await expect(search).toHaveCount(0);
    // The stub ranks four results, one of them a video the tab cannot turn.
    await expect(page.getByTestId("source-note")).toHaveText(/^Smart search: 4 results, .*, 1 is not an image the tab can turn\.$/);
    await filter(page, "Source", /^Search/);
    await expect(suspectCard(page, 12)).toBeVisible();
    await expect(suspectCard(page, 13)).toBeVisible();
    await expect(suspectCard(page, 15)).toHaveCount(0);

    await page.getByRole("button", { name: "Import CSV" }).click();
    const importer = page.getByRole("dialog", { name: "Import proposals" });
    const csv = ["asset_id,turn,confidence", `${orientationAsset(14)},90,0.64`, "not-an-id,90,", `${orientationAsset(15)},90,0.5`].join("\n");
    await importer.getByRole("textbox", { name: "CSV" }).fill(csv);
    await importer.getByRole("button", { name: "Import" }).click();
    await expect(importer.getByTestId("import-summary")).toHaveText(/^Import: .*, 2 rows rejected\.$/);
    const rejected = importer.getByRole("table", { name: "Rejected rows" });
    await expect(rejected.locator("tbody tr")).toHaveCount(2);
    await expect(rejected).toContainText("not-an-id");
    await expect(rejected).toContainText(orientationAsset(15));
    await importer.getByRole("button", { name: "Close" }).click();
    await filter(page, "Source", /^Imported/);
    await expect(suspectCard(page, 14).getByRole("button", { name: "Turn 90° clockwise (key 2)" }).getByTestId("proposed-mark")).toBeVisible();
    await expect(suspectCard(page, 14)).toContainText("0.64");
  });
});
