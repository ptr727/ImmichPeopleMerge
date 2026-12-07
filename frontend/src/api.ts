export const faceUrl = (faceId: string, size: 160 | 320): string => `/img/face/${encodeURIComponent(faceId)}?s=${size}`;

export const assetUrl = (assetId: string): string => `/img/asset/${encodeURIComponent(assetId)}?size=preview`;

export class HttpError extends Error {
  readonly status: number;
  constructor(url: string, status: number) {
    super(`Request to ${url} failed with HTTP ${status}`);
    this.status = status;
  }
}

export async function getJson<T>(url: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(url, { signal });
  if (!response.ok) throw new HttpError(url, response.status);
  return (await response.json()) as T;
}

export function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === "AbortError";
}

export function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export function immichLink(base: string | null, path: string): string | null {
  if (base === null || base === "") return null;
  return `${base.replace(/\/+$/, "")}${path}`;
}
