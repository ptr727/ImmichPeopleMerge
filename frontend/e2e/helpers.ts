import type { Page } from "@playwright/test";
import { BASE } from "./env";

export interface PersonSummary {
  id: string;
  name: string | null;
  face_count: number;
}

export async function people(base: string, limit = 50): Promise<PersonSummary[]> {
  const response = await fetch(`${base}/api/people?limit=${limit}`);
  return ((await response.json()) as { people: PersonSummary[] }).people;
}

export async function candidateCount(base: string, anchor: string): Promise<number> {
  const response = await fetch(`${base}/api/candidates?anchor=${anchor}`);
  return ((await response.json()) as { candidates: unknown[] }).candidates.length;
}

// A person with enough candidates for several bands, and few enough faces that the search answers in about a second.
export async function pickAnchor(base: string = BASE, minimum = 8, maxFaces = 5000): Promise<string> {
  for (const person of await people(base, 50)) {
    if (person.face_count > maxFaces) continue;
    if ((await candidateCount(base, person.id)) >= minimum) return person.id;
  }
  throw new Error("no anchor with enough candidates");
}

export async function openWorkbench(page: Page, base: string, anchor: string): Promise<void> {
  await page.goto(`${base}/#/?anchor=${anchor}`);
  await page.locator('[role="gridcell"][data-index]').first().waitFor();
}

export async function useTheme(page: Page, theme: "dark" | "light"): Promise<void> {
  await page.route("**/api/status", async (route) => {
    const response = await route.fetch();
    const body = (await response.json()) as { settings: Record<string, unknown> };
    body.settings.theme = theme;
    await route.fulfill({ response, json: body });
  });
}

export const cards = (page: Page) => page.locator('[role="gridcell"][data-index]');

// The people browser's cards. Candidate cards have a data-candidate-id, and these have a data-person-id.
export const personCards = (page: Page) => page.locator('[data-testid="people-grid"] [data-person-id]');

export async function openBrowser(page: Page, base: string): Promise<void> {
  await page.goto(`${base}/#/`);
  await personCards(page).first().waitFor();
}

// Reveals a card's actions by hovering it, then returns the action button by its visible role name.
export async function personAction(page: Page, personId: string, action: "add" | "unknown") {
  const card = page.locator(`[data-person-id="${personId}"]`).locator("xpath=..");
  await card.hover();
  return card.getByRole("button", { name: action === "add" ? /^Add faces to/ : /^Tag unknown faces as/ });
}

export async function chipState(page: Page): Promise<{ unnamedOnly: string | null; kind: string | null }> {
  return {
    unnamedOnly: await page.getByRole("button", { name: "Unnamed only" }).getAttribute("aria-pressed"),
    kind: await page.getByRole("radiogroup", { name: "Show" }).getByRole("radio", { checked: true }).textContent(),
  };
}
