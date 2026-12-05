const FORBIDDEN_KEYS = new Set(["__proto__", "constructor", "prototype"]);
const MAX_DEPTH = 32;
const MAX_LINE_LEN = 65536;

/** @param {unknown} value @returns {value is Record<string, unknown>} */
function isPlainObject(value) {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
  const proto = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

/** @param {unknown} value @param {number} depth */
function assertSafeValue(value, depth) {
  if (depth > MAX_DEPTH) throw new TypeError(`Config nesting exceeds max depth ${MAX_DEPTH}`);
  if (Array.isArray(value)) {
    for (const item of value) assertSafeValue(item, depth + 1);
    return;
  }
  if (isPlainObject(value)) {
    for (const key of Object.keys(value)) {
      if (FORBIDDEN_KEYS.has(key)) throw new TypeError(`Forbidden config key: ${key}`);
      assertSafeValue(value[key], depth + 1);
    }
  }
}

/**
 * @param {Record<string, unknown>} base
 * @param {Record<string, unknown>} overlay
 * @param {number} [depth=0]
 * @returns {Record<string, unknown>}
 */
export function mergeConfigObjects(base, overlay, depth = 0) {
  if (!isPlainObject(base) || !isPlainObject(overlay)) {
    throw new TypeError("base and overlay must be plain objects");
  }
  assertSafeValue(base, depth);
  assertSafeValue(overlay, depth);

  /** @type {Record<string, unknown>} */
  const out = structuredClone(base);
  for (const [key, value] of Object.entries(overlay)) {
    const prev = out[key];
    if (isPlainObject(prev) && isPlainObject(value)) {
      out[key] = mergeConfigObjects(prev, value, depth + 1);
    } else {
      out[key] = structuredClone(value);
    }
  }
  return out;
}

/** @param {AsyncIterable<string | Uint8Array>} iterable @returns {Promise<Record<string, unknown>>} */
export async function mergeConfigStream(iterable) {
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let buffer = "";
  /** @type {Record<string, unknown>} */
  let acc = {};

  for await (const chunk of iterable) {
    buffer += typeof chunk === "string" ? chunk : decoder.decode(chunk, { stream: true });
    if (buffer.length > MAX_LINE_LEN && !buffer.includes("\n")) {
      throw new RangeError(`NDJSON record exceeded max length ${MAX_LINE_LEN}`);
    }
    let idx = buffer.indexOf("\n");
    while (idx !== -1) {
      const rawLine = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 1);
      if (rawLine.length > MAX_LINE_LEN) {
        throw new RangeError(`NDJSON record exceeded ${MAX_LINE_LEN}`);
      }
      const line = rawLine.trim();
      if (line.length > 0) acc = mergeConfigObjects(acc, JSON.parse(line));
      idx = buffer.indexOf("\n");
    }
  }
  const rawTrailing = buffer + decoder.decode();
  if (rawTrailing.length > MAX_LINE_LEN) {
    throw new RangeError(`NDJSON record exceeded ${MAX_LINE_LEN}`);
  }
  const trailing = rawTrailing.trim();
  if (trailing.length > 0) acc = mergeConfigObjects(acc, JSON.parse(trailing));
  return acc;
}
