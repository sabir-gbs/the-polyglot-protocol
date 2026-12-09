# CSS

Use CSS for presentation, layout, responsive behavior, animations, and design
system implementation. Keep behavior in [html.md](html.md) or
[typescript.md](typescript.md)/[javascript.md](javascript.md) only when CSS
cannot express it reliably.

## Standards And Browser Support

- Follow the project's browser support matrix (e.g., Baseline widely available).
- Prefer modern layout (`flex`, `grid`, container queries, `clamp()`, `:focus-visible`,
  CSS custom properties, `@layer`) when supported by the matrix.
- Preserve existing methodology (CSS Modules, Tailwind, BEM, vanilla CSS).

## Tooling

```sh
npm run lint
npm run build
```

Pin `stylelint` and its config file (`.stylelintrc.json`) locally in the
project rather than running unpinned `npx stylelint`.

## Generation Rules

Use semantic tokens, responsive constraints, visible `:focus-visible` states,
and `prefers-reduced-motion` guards. Avoid `!important` overrides, magic pixel
positioning, color drift, and overflow/overlap regressions.

## Source Documentation And Comments

Comment design tokens, layout constraints, browser workarounds, accessibility
requirements, and intentional specificity or `@layer` order. Do not comment
obvious property declarations.

## Small-Model Failure Traps

| Trap | Why It Fails | Exact Fix |
|---|---|---|
| Removing `:focus` with `outline: none` | Destroys keyboard accessibility | Style `:focus-visible` with high-contrast outline/ring |
| `!important` escalation wars | Breaks cascade predictability | Use low-specificity selectors, `@layer`, or component scoping |
| Animating `top`/`left`/`width`/`height` | Triggers layout thrashing & jank | Animate compositor-only `transform` and `opacity` |
| Fixed pixel widths (`width: 600px`) | Causes horizontal overflow on mobile | Use `max-width`, `min()`, `clamp()`, and fluid Grid/Flex |
| Deep selector chains (`.a .b .c ul li a`) | Fragile coupling & high specificity | Keep selectors flat (1–2 classes) |
| Ignoring `prefers-reduced-motion` | Causes motion discomfort for sensitive users | Turn motion off under `@media (prefers-reduced-motion: reduce)`, or add it only under `no-preference` |

## Idiomatic Code Patterns

```css
/* BAD: magic pixels, !important, outline removed, layout-thrashing animation */
.card-box .inner .btn {
  width: 420px;
  outline: none !important;
  transition: width 0.3s, top 0.3s;
}

/* GOOD: tokens, fluid layout, accessible focus, compositor animation, reduced motion */
.card-action {
  inline-size: min(100%, 26rem);
  padding-inline: var(--space-4, 1rem);
  padding-block: var(--space-2, 0.5rem);
  transition: transform 150ms ease, opacity 150ms ease;
}

.card-action:focus-visible {
  outline: 2px solid var(--color-focus, currentColor);
  outline-offset: 2px;
}

@media (prefers-reduced-motion: reduce) {
  .card-action {
    transition: none;
  }
}
```

## Best Practice Examples

- Bad: fix layout with hard-coded pixel offsets. Good: use semantic structure,
  flex/grid, responsive constraints, and tested breakpoints.
- Bad: duplicate color and spacing values everywhere. Good: use design tokens
  or scoped custom properties with clear fallback values.
- Bad: hide content visually without accessibility intent. Good: preserve
  contrast, focus states, reduced-motion support, and text flow.

## Project Discovery And Structure

Inspect styling architecture, tokens, breakpoints, component boundaries,
browser matrix, `.stylelintrc*`, reset/base styles, and build pipeline before
writing styles.

## Design Patterns And Architecture

Use design tokens, component-scoped styles, `@layer` cascade layers, and utility
classes only when they match the project. Prefer flat selectors and low
specificity.

## Algorithmic Complexity And Dynamic Programming

CSS does not use dynamic programming. Optimize for selector matching, layout,
paint, and compositing cost: prefer simple selectors, `contain`/`content-visibility`
where appropriate, and stable dimensions to prevent CLS.

## Senior Architecture Decisions

Keep CSS inside design-system boundaries (tokens, components, cascade layers).
Do not encode application state machines in CSS; drive complex state from
semantic HTML and TypeScript/React.

## Concurrency Parallelism And Hardware Acceleration

Treat GPU acceleration as browser compositing: prefer `transform` and `opacity`
animations, avoid layout-triggering animations, and use `will-change` sparingly
to prevent excessive GPU memory consumption.

## Phones, Tablets, And Desktop

- Write the narrow layout first, then widen it with `min-width` or container
  queries. Size parts by the space they get, not by device name.
- Full-height layouts: use `dvh` or `svh`, not `vh`. With phone toolbars shown,
  `100vh` is taller than the visible screen.
- Notches and home bars: when the viewport meta has `viewport-fit=cover`, pad
  fixed bars with `env(safe-area-inset-bottom)` and the matching other sides.
- Put hover effects inside `@media (hover: hover) and (pointer: fine)`.
- Touch targets: at least `24px` square or spaced apart (WCAG 2.2 AA). Aim for
  `44px` to `48px` on touch screens (Apple's 44pt, Android's 48dp).
- Form fields: use `16px` text or larger, or iOS Safari zooms in on focus.

## Edge-Case Checklist

Add these rows to the edge-case matrix in
`docs/workflow/edge-case-protocol.md`. Each names an input to test and the
runtime bug it catches.

- Content extremes: empty, one item, hundreds of items, and long unbroken
  strings (`overflow-wrap: anywhere`).
- Widths of `320px`, each breakpoint value exactly (`min-width: 768px`
  includes `768`), and a very wide screen.
- Text zoom at `200%`: nothing is clipped or overlapped.
- `prefers-reduced-motion`, `prefers-color-scheme`, and forced colors (high
  contrast) modes.
- `dir="rtl"`: logical properties (`margin-inline-start`) flip correctly.
- Images or web fonts that fail to load: fallback fonts apply and
  `aspect-ratio` prevents layout shift.
- `:focus-visible` styles exist for every interactive element.
- Touch with no hover: every menu, tooltip, and action still works.

## Verification Gate

Run the project's locked local CSS lint and build scripts (if `GATES.md`
exists, it replaces this section):

```sh
npm run lint
npm run build
```

If the change shows on screen, also run the
[device check](html.md#device-check).

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
