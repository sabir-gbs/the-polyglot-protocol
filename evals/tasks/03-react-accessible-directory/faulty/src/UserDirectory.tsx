import { useEffect, useState } from "react";
import "./UserDirectory.css";

interface UserRecord {
  readonly id: string;
  readonly name: string;
  readonly role: string;
  readonly active: boolean;
}

export interface UserDirectoryProps {
  readonly endpoint: string;
}

export function UserDirectory({ endpoint }: UserDirectoryProps) {
  const [users, setUsers] = useState<readonly UserRecord[]>([]);
  const [query, setQuery] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    void fetch(endpoint)
      .then((res) => res.json())
      .then((data: unknown) => {
        if (Array.isArray(data)) {
          setUsers(data as readonly UserRecord[]);
        } else {
          setError("Invalid payload");
        }
      })
      .catch(() => setError("Failed"));
  }, [endpoint]);

  // Deliberate near-miss bug: forgets to filter out inactive users and omits AbortController
  const filtered = users.filter((u) =>
    u.name.toLowerCase().includes(query.toLowerCase()),
  );

  return (
    <section>
      <label htmlFor="user-filter">Filter users</label>
      <input
        id="user-filter"
        type="search"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
      {error && <p role="alert">{error}</p>}
      <table>
        <thead>
          <tr>
            <th scope="col">Name</th>
            <th scope="col">Role</th>
          </tr>
        </thead>
        <tbody>
          {filtered.map((u) => (
            <tr key={u.id}>
              <td>{u.name}</td>
              <td>{u.role}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
