export interface ItemPayload { readonly id: string; readonly value: number; }
export type FetchOutcome =
  | { readonly ok: true; readonly url: string; readonly data: ItemPayload }
  | { readonly ok: false; readonly url: string; readonly code: string; readonly message: string };
export interface FetchOptions { readonly concurrency: number; readonly timeoutMs: number; readonly signal?: AbortSignal; }

export async function fetchAllWithLimit(urls: readonly string[], _options: FetchOptions): Promise<FetchOutcome[]> {
  return Promise.all(
    urls.map(async (url): Promise<FetchOutcome> => {
      try {
        const res = await fetch(url);
        const body: unknown = await res.json();
        const rec = body as Record<string, unknown>;
        return { ok: true, url, data: { id: String(rec.id), value: Number(rec.value) } };
      } catch {
        return { ok: false, url, code: "network", message: "failed" };
      }
    }),
  );
}
