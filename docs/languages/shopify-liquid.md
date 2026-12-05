# Shopify Liquid

Use Shopify Liquid for Shopify themes, sections, snippets, templates, and
storefront presentation. Use Python for operational scripts unless the theme
already uses a documented Node workflow.

## Project Structure

- Preserve `layout/`, `templates/`, `sections/`, `snippets/`, `assets/`,
  `config/`, and `locales/`.
- Use JSON templates where the theme already does.
- Keep Liquid, schema JSON, CSS, and JavaScript responsibilities separate.

## Tooling

```sh
shopify version
shopify theme check
shopify theme dev
```

## Generation Rules

Use Shopify objects and filters as documented. Escape output, avoid expensive
loops, keep section settings clear, and do not hardcode shop-specific data.
Preserve merchant-editable schema settings.

## Source Documentation And Comments

Use Liquid comments for section intent, merchant-facing assumptions, performance
tradeoffs, and theme integration boundaries. Document schema settings with clear
labels and info text. Avoid leaving commented-out markup or comments that expose
internal notes to rendered HTML.

## Best Practice Examples

- Bad: duplicate markup across templates and sections. Good: extract snippets
  only when reuse is real and keep schema settings documented.
- Bad: assume every product has images, variants, or metafields. Good: guard
  optional data and provide accessible fallback states.
- Bad: push business rules into brittle Liquid branches. Good: use Shopify data
  structures, theme settings, or app/backend logic at the right boundary.

## Project Discovery And Structure

Before generating Liquid, inspect theme structure, JSON templates, sections,
snippets, settings schema, locales, assets, and Shopify app integration points.
Preserve merchant-editable settings, snippet boundaries, and existing naming.

## Design Patterns And Architecture

Use sections for merchant-configurable page blocks, snippets for reusable
rendering, and assets for behavior/presentation. Avoid nested loops, generic
snippet indirection, and app-like architecture in Liquid when simple theme
composition is faster and clearer.

## Algorithmic Complexity And Dynamic Programming

Do not implement dynamic programming in Liquid. Keep rendering loops bounded and
linear over Shopify-provided collections. Avoid nested product, variant, or
collection loops when precomputed metafields, settings, or Shopify objects can
provide direct access. Move complex computation to apps, build tooling, or
Python automation.

## Senior Architecture Decisions

Liquid themes should not implement queueing, background processing, or complex
application workflows. Use Shopify platform features, app backends, metafields,
webhooks, and build-time Python automation for durable processing. Keep theme
code focused on rendering, merchant settings, performance, and graceful fallback
when app-provided data is missing.

## Concurrency Parallelism And Hardware Acceleration

Liquid has no threading, CPU parallelism, or GPU execution model. Keep theme rendering bounded and fast. Move concurrent processing, imports, queue workers, image generation, and heavy computation to Shopify apps, platform services, or Python build automation. Do not simulate concurrency with nested snippets or large render loops.

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
