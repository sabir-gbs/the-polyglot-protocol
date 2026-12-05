const FORBIDDEN_KEYS = new Set(["__proto__", "constructor", "prototype"]);

/** @param {unknown} value @returns {value is Record<string, unknown>} */
function isPlainObject(value) {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * Near-miss bug: shallow spread aliases nested objects (mutating the result
 * mutates the caller's base), only checks top-level forbidden keys, and never
 * enforces the 32-level depth limit or NDJSON line-length limit.
 * @param {Record<string, unknown>} base
 * @param {Record<string, unknown>} overlay
 * @returns {Record<string, unknown>}
 */
export function mergeConfigObjects(base, overlay) {
  if (!isPlainObject(base) || !isPlainObject(overlay)) {
    throw new TypeError("base and overlay must be plain objects");
  }
  for (const key of Object.keys(overlay)) {
    if (FORBIDDEN_KEYS.has(key)) throw new TypeError(`Forbidden config key: ${key}`);
  }
  return { ...base, ...overlay };
}

/** @param {AsyncIterable<string | Uint8Array>} iterable @returns {Promise<Record<string, unknown>>} */
export async function mergeConfigStream(iterable) {
  const decoder = new TextDecoder("utf-8");
  let buffer = "";
  /** @type {Record<string, unknown>} */
  let acc = {};
  for await (const chunk of iterable) {
    buffer += typeof chunk === "string" ? chunk : decoder.decode(chunk);
  }
  for (const line of buffer.split("\n")) {
    const trimmed = line.trim();
    if (trimmed.length > 0) acc = mergeConfigObjects(acc, JSON.parse(trimmed));
  }
  return acc;
}
