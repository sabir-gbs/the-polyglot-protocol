import assert from "node:assert/strict";
import http from "node:http";
import test from "node:test";
import { fetchAllWithLimit } from "../src/worker.ts";

test("hidden: concurrency cap, order, body timeout, pre-abort, mixed errors", async () => {
  let active = 0;
  let peak = 0;
  const server = http.createServer((req, res) => {
    active++;
    peak = Math.max(peak, active);
    const done = (status: number, body: string) => {
      active--;
      res.writeHead(status, { "content-type": "application/json" });
      res.end(body);
    };
    if (req.url === "/ok-1") return setTimeout(() => done(200, JSON.stringify({ id: "1", value: 10 })), 30);
    if (req.url === "/ok-2") return setTimeout(() => done(200, JSON.stringify({ id: "2", value: 20 })), 20);
    if (req.url === "/bad-json") return setTimeout(() => done(200, "{broken"), 10);
    if (req.url === "/bad-shape") return setTimeout(() => done(200, JSON.stringify({ id: 99 })), 10);
    if (req.url === "/err-500") return setTimeout(() => done(500, "{}"), 10);
    if (req.url === "/slow-body") {
      res.writeHead(200, { "content-type": "application/json" });
      res.write('{"id":"x",');
      const timer = setTimeout(() => { active = Math.max(0, active - 1); res.end('"value":1}'); }, 400);
      req.on("close", () => { clearTimeout(timer); active = Math.max(0, active - 1); });
      return;
    }
    if (req.url === "/body-reset") {
      res.writeHead(200, { "content-type": "application/json", "content-length": "64" });
      res.write('{"id":"x",');
      setTimeout(() => { active = Math.max(0, active - 1); res.socket?.destroy(); }, 15);
      return;
    }
    done(404, "{}");
  });

  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const addr = server.address();
  assert.ok(addr && typeof addr === "object");
  const base = `http://127.0.0.1:${addr.port}`;

  try {
    const urls = [`${base}/ok-1`, `${base}/bad-json`, `${base}/bad-shape`, `${base}/err-500`, `${base}/slow-body`, `${base}/body-reset`, `${base}/ok-2`];
    const results = await fetchAllWithLimit(urls, { concurrency: 2, timeoutMs: 120 });
    assert.equal(results.length, 7);
    assert.ok(peak <= 2, `peak concurrency ${peak} exceeded 2`);
    assert.deepEqual(results[0], { ok: true, url: urls[0], data: { id: "1", value: 10 } });
    assert.equal(results[1]?.ok, false);
    if (!results[1]?.ok) assert.equal(results[1]?.code, "invalid-json");
    assert.equal(results[2]?.ok, false);
    if (!results[2]?.ok) assert.equal(results[2]?.code, "invalid-shape");
    assert.equal(results[3]?.ok, false);
    if (!results[3]?.ok) assert.equal(results[3]?.code, "http");
    assert.equal(results[4]?.ok, false);
    if (!results[4]?.ok) assert.equal(results[4]?.code, "timeout");
    assert.equal(results[5]?.ok, false);
    if (!results[5]?.ok) assert.equal(results[5]?.code, "network");
    assert.deepEqual(results[6], { ok: true, url: urls[6], data: { id: "2", value: 20 } });

    await assert.rejects(() => fetchAllWithLimit(urls, { concurrency: Number.NaN, timeoutMs: 50 }), RangeError);

    const ac = new AbortController();
    ac.abort();
    const aborted = await fetchAllWithLimit([`${base}/ok-1`, `${base}/ok-2`], { concurrency: 1, timeoutMs: 50, signal: ac.signal });
    assert.equal(aborted.every((r) => !r.ok && r.code === "aborted"), true);

    console.log(`HIDDEN_OK ${process.env.POLYGLOT_HIDDEN_NONCE ?? ""}`);
  } finally {
    server.close();
  }
});
