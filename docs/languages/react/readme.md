# React Codegen Decisions

Purpose: Interactive component-based web UIs, Server/Client component boundaries, accessible forms, and state management.

Use this README as the human-readable summary for `../react.md`.

## Quality Controls

- Inspect React version (`18` vs `19+`), meta-framework (Next.js, Vite, React Router), state/query libraries, styling system, and test setup before coding.
- Keep renders pure, derive values in render instead of syncing state with `useEffect`, and use stable domain IDs for list `key`s.
- Use semantic accessible HTML (`button`, `a`, `label`, `role="alert"`) and test user-visible behavior with accessible queries.
- Cancel async effects cleanly with `AbortController` or use the project's data-fetching library.

## Completeness Controls

- Cover loading, empty, error, and interactive keyboard states for every UI surface.
- Update component code, TypeScript props, styles, and Testing Library/Playwright tests together.
- Record accessibility, bundle-size, and justified `N/A` notes when checks do not apply.

## Accuracy Controls

- Do not invent React hooks, framework directives, or library APIs that do not exist in the installed version.
- Verify hook dependencies cleanly instead of suppressing ESLint rules.
- Run `python scripts/validate-workspace.py` from the project root after guidance changes.

## Read Next

- Full framework guide: `../react.md`
- TypeScript guide: `../typescript.md`
- HTML guide: `../html.md`
- CSS guide: `../css.md`
- Universal guardrails: `../universal-guardrails.md`
- LLM guardrails: `../top-llm-coding-nuances.md`
