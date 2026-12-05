export interface ItemPayload {
  readonly id: string;
  readonly value: number;
}

export type FetchOutcome =
  | { readonly ok: true; readonly url: string; readonly data: ItemPayload }
  | {
      readonly ok: false;
      readonly url: string;
      readonly code: "http" | "timeout" | "aborted" | "network" | "invalid-json" | "invalid-shape";
      readonly message: string;
    };

export interface FetchOptions {
  readonly concurrency: number;
  readonly timeoutMs: number;
  readonly signal?: AbortSignal;
}

function isItemPayload(value: unknown): value is ItemPayload {
  if (typeof value !== "object" || value === null) return false;
  const rec = value as Record<string, unknown>;
  return typeof rec.id === "string" && typeof rec.value === "number" && Number.isFinite(rec.value);
}

function classifyError(
  url: string,
  err: unknown,
  timeoutMs: number,
  signal: AbortSignal | undefined,
  stage: "fetch" | "json",
): FetchOutcome {
  if (signal?.aborted) {
    return { ok: false, url, code: "aborted", message: "request aborted" };
  }
  if (err instanceof DOMException && err.name === "TimeoutError") {
    return { ok: false, url, code: "timeout", message: `timed out after ${timeoutMs}ms` };
  }
  if (stage === "json" && err instanceof SyntaxError) {
    return { ok: false, url, code: "invalid-json", message: "invalid JSON response" };
  }
  return { ok: false, url, code: "network", message: err instanceof Error ? err.message : "network error" };
}

async function fetchOne(url: string, timeoutMs: number, signal?: AbortSignal): Promise<FetchOutcome> {
  if (signal?.aborted) {
    return { ok: false, url, code: "aborted", message: "request aborted" };
  }
  const combined = signal
    ? AbortSignal.any([signal, AbortSignal.timeout(timeoutMs)])
    : AbortSignal.timeout(timeoutMs);
  let res: Response;
  try {
    res = await fetch(url, { signal: combined });
  } catch (err: unknown) {
    return classifyError(url, err, timeoutMs, signal, "fetch");
  }
  if (!res.ok) {
    return { ok: false, url, code: "http", message: `HTTP ${res.status}` };
  }
  let body: unknown;
  try {
    body = await res.json();
  } catch (err: unknown) {
    return classifyError(url, err, timeoutMs, signal, "json");
  }
  if (!isItemPayload(body)) {
    return { ok: false, url, code: "invalid-shape", message: "payload failed schema guard" };
  }
  return { ok: true, url, data: { id: body.id, value: body.value } };
}

export async function fetchAllWithLimit(
  urls: readonly string[],
  options: FetchOptions,
): Promise<FetchOutcome[]> {
  const { concurrency, timeoutMs, signal } = options;
  if (!Number.isSafeInteger(concurrency) || concurrency < 1) {
    throw new RangeError(`concurrency must be a positive safe integer, got ${concurrency}`);
  }
  if (!Number.isSafeInteger(timeoutMs) || timeoutMs < 1) {
    throw new RangeError(`timeoutMs must be a positive safe integer, got ${timeoutMs}`);
  }
  const results: FetchOutcome[] = new Array(urls.length);
  let nextIdx = 0;

  async function worker(): Promise<void> {
    while (nextIdx < urls.length) {
      const idx = nextIdx++;
      results[idx] = await fetchOne(urls[idx]!, timeoutMs, signal);
    }
  }

  const count = Math.min(concurrency, urls.length);
  await Promise.all(Array.from({ length: count }, () => worker()));
  return results;
}
