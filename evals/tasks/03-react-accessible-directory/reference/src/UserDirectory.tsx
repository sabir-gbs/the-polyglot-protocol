import { useEffect, useState } from "react";
import "./UserDirectory.css";

export interface DirectoryUser {
  readonly id: string;
  readonly name: string;
  readonly role: string;
  readonly active: boolean;
}

function isDirectoryUserArray(value: unknown): value is DirectoryUser[] {
  return (
    Array.isArray(value) &&
    value.every((entry) => {
      if (typeof entry !== "object" || entry === null) return false;
      const rec = entry as Record<string, unknown>;
      return (
        typeof rec.id === "string" &&
        typeof rec.name === "string" &&
        typeof rec.role === "string" &&
        typeof rec.active === "boolean"
      );
    })
  );
}

type LoadState =
  | { readonly status: "loading" }
  | { readonly status: "error"; readonly message: string }
  | { readonly status: "ready"; readonly users: readonly DirectoryUser[] };

export function UserDirectory({ endpoint = "/api/users" }: { endpoint?: string }) {
  const [query, setQuery] = useState("");
  const [state, setState] = useState<LoadState>({ status: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    setState({ status: "loading" });
    fetch(endpoint, { signal: controller.signal })
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const body: unknown = await res.json();
        if (!isDirectoryUserArray(body)) throw new Error("Invalid user payload");
        setState({ status: "ready", users: body });
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setState({ status: "error", message: err instanceof Error ? err.message : "Load error" });
      });
    return () => controller.abort();
  }, [endpoint]);

  const term = query.trim().toLowerCase();
  const visible =
    state.status === "ready"
      ? state.users.filter(
          (u) => u.active && (u.name.toLowerCase().includes(term) || u.role.toLowerCase().includes(term)),
        )
      : [];

  return (
    <section className="directory" aria-label="User directory">
      <label htmlFor="user-search">Filter users</label>
      <input id="user-search" className="directory-search" type="search" value={query} onChange={(e) => setQuery(e.target.value)} />
      {state.status === "loading" && <p role="status">Loading…</p>}
      {state.status === "error" && <p role="alert">{state.message}</p>}
      {state.status === "ready" && visible.length === 0 && <p>No matching users.</p>}
      {state.status === "ready" && visible.length > 0 && (
        <table>
          <thead><tr><th scope="col">Name</th><th scope="col">Role</th></tr></thead>
          <tbody>
            {visible.map((u) => <tr key={u.id}><td>{u.name}</td><td>{u.role}</td></tr>)}
          </tbody>
        </table>
      )}
    </section>
  );
}
