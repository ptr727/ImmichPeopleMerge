export const SMALL = process.env.E2E_SMALL_URL ?? "http://127.0.0.1:8080";
export const LARGE = process.env.E2E_LARGE_URL ?? "";
export const OUT = process.env.E2E_OUT ?? "test-results";
// The large corpus gives grids of thousands of cards and several bands, the small one only a handful.
export const BASE = LARGE !== "" ? LARGE : SMALL;
