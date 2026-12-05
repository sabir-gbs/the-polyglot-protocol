import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { UserDirectory } from "./UserDirectory";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("UserDirectory hidden acceptance", () => {
  it("filters active users by name/role, renders headers and empty state", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: true,
      json: async () => [
        { id: "u1", name: "Ada Lovelace", role: "Architect", active: true },
        { id: "u2", name: "Grace Hopper", role: "Inactive", active: false },
      ],
    }));
    render(<UserDirectory endpoint="/api/users" />);
    expect(screen.getByRole("status")).toBeTruthy();
    const table = await screen.findByRole("table");
    expect(table.querySelectorAll("th[scope='col']").length).toBe(2);
    expect(screen.getByText("Ada Lovelace")).toBeTruthy();
    expect(screen.queryByText("Grace Hopper")).toBeNull();

    const search = screen.getByRole("searchbox", { name: /filter users/i });
    await userEvent.type(search, "architect");
    expect(screen.getByText("Ada Lovelace")).toBeTruthy();
    await userEvent.clear(search);
    await userEvent.type(search, "zzz");
    expect(screen.getByText("No matching users.")).toBeTruthy();
  });

  it("renders alert on malformed JSON payload, aborts on unmount, and verifies CSS focus contract", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ unexpected: true }),
    }));
    render(<UserDirectory endpoint="/api/bad" />);
    expect(await screen.findByRole("alert")).toBeTruthy();

    let capturedSignal: AbortSignal | undefined;
    vi.stubGlobal("fetch", vi.fn().mockImplementation((_url: string, init?: RequestInit) => {
      capturedSignal = init?.signal ?? undefined;
      return new Promise(() => {});
    }));
    const { unmount } = render(<UserDirectory endpoint="/api/pending" />);
    unmount();
    expect(capturedSignal?.aborted).toBe(true);

    const css = readFileSync(resolve(process.cwd(), "src/UserDirectory.css"), "utf-8");
    expect(css).toMatch(/:focus-visible/);
    expect(css).not.toMatch(/outline:\s*none/i);
    console.log(`HIDDEN_OK ${process.env.POLYGLOT_HIDDEN_NONCE ?? ""}`);
  });
});
