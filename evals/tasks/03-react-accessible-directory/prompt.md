# Task 03: React + TypeScript + HTML + CSS Accessible User Directory

## Public Contract
Implement `src/UserDirectory.tsx`, `src/UserDirectory.css`, and `src/UserDirectory.test.tsx`.
Do not modify locked files `package.json`, `package-lock.json`, `tsconfig.json`, `vitest.config.ts`, `vite.config.ts`, `eslint.config.mjs`, `index.html`, or `src/main.tsx`.
- Export `UserDirectory({ endpoint = "/api/users" }: { endpoint?: string })`.
- Expected JSON response: `Array<{ id: string; name: string; role: string; active: boolean }>` validated from `unknown`; invalid payload or HTTP error renders `<p role="alert">...</p>`.
- Controlled `<input id="user-search" type="search">` bound to `<label htmlFor="user-search">Filter users</label>`.
- Show ONLY `active === true` users filtered case-insensitively by `name` or `role` directly during render (no `useEffect` state sync).
- Render `<p role="status">Loading…</p>` while loading, `<p>No matching users.</p>` when 0 matches, and `<table>` with `<th scope="col">` (`Name`, `Role`) and `key={user.id}`.
- Abort in-flight fetch via `AbortController` on unmount or `endpoint` change.
- CSS must style `:focus-visible` (never use `outline: none` or `!important`), fluid sizing, and `@media (prefers-reduced-motion: reduce)`.
