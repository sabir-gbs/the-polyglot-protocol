# HTML

Use HTML for document structure and accessible user interface semantics. Pair
with [css.md](css.md) for presentation and [typescript.md](typescript.md) /
[javascript.md](javascript.md) / [react.md](react.md) only for behavior that
HTML cannot handle declaratively.

## Standards

- Follow WHATWG HTML living standards and the project's browser matrix.
- Use semantic elements (`header`, `nav`, `main`, `section`, `article`, `footer`,
  `button`, `a`, `dialog`) before generic `div` or `span`.
- Keep forms, labels, heading hierarchy, and ARIA attributes accessible.

## Tooling

```sh
npm run lint
npm run build
```

Use locally pinned `html-validate` for static `.html` files and
`eslint-plugin-jsx-a11y` for React/TSX markup.

## Generation Rules

Keep heading order logical (`h1` -> `h2` -> `h3` without skipped levels), make
all controls keyboard-operable, bind every `<label for="...">` (or `htmlFor` in
JSX) to its input, and never rely on `placeholder` as a label. Avoid inline
`onclick` handlers and non-tabular layout tables.

- Render untrusted data only through the template engine's output encoding, and keep its default escaping on.
- Do not join untrusted data into markup as strings. Use `textContent`, not `innerHTML`, for untrusted text.
- Do not put untrusted data in `<script>` blocks or event-handler attributes. In CSS, untrusted data may only be a validated property value.
- Add a Content Security Policy as a second layer. It does not replace escaping.

## Source Documentation And Comments

Use HTML comments sparingly for template boundaries, server-rendered insertion
points, and accessibility rationale. Do not leave commented-out markup blocks
or comments that restate element names.

## Small-Model Failure Traps

| Trap | Why It Fails | Exact Fix |
|---|---|---|
| `<div onclick="...">` for buttons | No keyboard focus, Enter/Space, or screen-reader role | Use `<button type="button">` |
| `<button>` inside `<form>` without `type` | Defaults to `type="submit"` and submits unexpectedly | Always set explicit `type="button"` or `type="submit"` |
| Missing `<label>` / placeholder-only input | Inaccessible; label vanishes on focus | Pair `<label for="id">` (`htmlFor` in JSX) with matching `id` |
| Broken heading levels (`<h1>` -> `<h4>`) | Breaks assistive navigation outline | Nest headings sequentially (`h1`, `h2`, `h3`) |
| `target="_blank"` without `rel` | Reverse tabnabbing / opener leak on older browsers | Add `rel="noopener noreferrer"` |
| Redundant or wrong ARIA (`role="button"` on `<a>`) | Conflicts with native keyboard semantics | Prefer native HTML elements over ARIA patches |

## Idiomatic Code Patterns

```html
<!-- BAD: clickable div, missing label, implicit submit button, missing alt -->
<div class="card">
  <img src="/logo.png">
  <form>
    <input placeholder="Email">
    <div onclick="cancel()">Cancel</div>
    <button>Save</button>
  </form>
</div>

<!-- GOOD: semantic landmarks, explicit labels, accessible error & button types -->
<article class="card">
  <img src="/logo.png" alt="Acme Portal" width="120" height="32" />
  <form method="post" action="/subscribe">
    <label for="subscriber-email">Email address</label>
    <input
      id="subscriber-email"
      name="email"
      type="email"
      autocomplete="email"
      required
      aria-describedby="subscriber-email-error"
    />
    <p id="subscriber-email-error" role="alert" hidden></p>
    <button type="button" data-action="cancel">Cancel</button>
    <button type="submit">Save</button>
  </form>
</article>
```

## Best Practice Examples

- Bad: use clickable `div` elements for actions. Good: use `button`, `a`,
  labels, headings, and landmarks with accessible names.
- Bad: place form validation only in placeholder text. Good: use labels,
  native constraints, `aria-describedby` error text, and server-side parity.
- Bad: omit image dimensions or `alt` text. Good: set `width`/`height` to avoid
  layout shift (CLS) and provide meaningful `alt` (or `alt=""` for decorative).

## Project Discovery And Structure

Inspect templates, components, routing, SSR/SSG conventions, accessibility
linters (`html-validate`, `eslint-plugin-jsx-a11y`), and existing `data-*` test
hooks before editing markup.

## Design Patterns And Architecture

Use semantic composition, reusable partials/components, progressive enhancement,
and accessible landmarks. Avoid div-soup wrappers that force brittle CSS or JS.

## Algorithmic Complexity And Dynamic Programming

HTML does not implement dynamic programming. Reduce runtime cost by keeping DOM
depth shallow, avoiding duplicated hidden markup, and using lazy loading
(`loading="lazy"`) for offscreen media.

## Senior Architecture Decisions

HTML expresses document structure, not distributed state. Keep async retries,
queues, and state machines in the application layer while exposing accessible
loading (`role="status"`) and error (`role="alert"`) states in markup.

## Concurrency Parallelism And Hardware Acceleration

Keep DOM trees lean and use `width`/`height`, responsive `srcset`, and `defer`
scripts so browser parsing, layout, and compositing run smoothly without render
blocking.

## Phones, Tablets, And Desktop

- Set `<meta name="viewport" content="width=device-width, initial-scale=1">`.
  Never add `user-scalable=no` or `maximum-scale=1`: they limit zoom.
- Give each field the `type`, `inputmode`, and `autocomplete` that bring up the
  right on-screen keyboard (`type="tel"`, `inputmode="numeric"`).
- Serve images with `srcset` and `sizes`, so a phone does not download the
  desktop file and a high-density screen stays sharp.
- Nothing may depend on hover alone. Touch screens have no reliable hover.

### Device Check

When markup, styles, or browser behavior change, open the changed pages in each
of these Playwright device profiles, or in the project's own list if it has one:

| Surface | Profile | Engine |
|---|---|---|
| iPhone | `iPhone 13` | WebKit |
| iPad | `iPad (gen 7)` | WebKit |
| Android phone | `Pixel 7` | Chromium |
| Android tablet | `Galaxy Tab S4` | Chromium |
| Desktop | `Desktop Chrome`, `Desktop Safari` | Chromium, WebKit |

Check phones and tablets upright and in their `landscape` profiles: no sideways
scroll, no clipped or covered control, and every action works by tap.

Emulation is not a real device. Playwright's WebKit is not iOS Safari, and the
emulator shows no on-screen keyboard or browser toolbars. Report which profiles
ran. Report the check as `BLOCKED` when the tool is missing, and real-device
behavior as `BLOCKED` when no device was used.

## Edge-Case Checklist

Add these rows to the edge-case matrix in
`docs/workflow/edge-case-protocol.md`. Each names an input to test and the
runtime bug it catches.

- Zero items, one item, and very long text or long words with no spaces: the
  layout and meaning hold.
- User text containing `<`, `&`, and quotes: it renders as text, never markup.
- Form fields left empty, whitespace only, at max length, and with a bad
  format: each shows an error tied to its field (`aria-describedby`,
  `aria-invalid`).
- Keyboard only: every control is reachable with Tab, works with Enter or
  Space, and shows a visible focus ring.
- Right-to-left text (`dir="rtl"`) and multi-byte characters.
- Missing optional data (no image, no description): no broken element or empty
  label remains.
- Phone upright and sideways, tablet, and desktop window: no control hides
  behind a toolbar, notch, or on-screen keyboard.

## Verification Gate

Run the project's locked local HTML/accessibility lint and build scripts (never
fetch unpinned `npx` packages; if `GATES.md` exists, it replaces this section):

```sh
npm run lint
npm run build
```

If the change shows on screen, also run the [device check](#device-check).

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
