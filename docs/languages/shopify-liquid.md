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

## Small-Model Failure Traps

| Trap | Why It Fails | Exact Fix |
|---|---|---|
| `{{ search.terms }}` with no filter | Shopper input runs as HTML | `{{ search.terms \| escape }}` |
| `{% if value %}` to mean not empty | An empty string and `0` are true | `{% if value != blank %}` |
| Looping a collection without `paginate` | Stops after 50 products | Wrap the loop in `{% paginate %}` |
| `{% include 'card' %}` | Deprecated, and shares the caller's variables | `{% render 'card', product: product %}` |
| `{{ product.price }}` | Prints cents: `1999` | `{{ product.price \| money }}` |
| `a or b and c` | Read from right to left, with no parentheses | Nest `if` tags |

## Idiomatic Code Patterns

```liquid
{%- comment -%} BAD: unescaped input, cents shown raw, no paging {%- endcomment -%}
<h2>{{ search.terms }}</h2>
{% for product in collection.products %}
  <img src="{{ product.featured_image | image_url: width: 400 }}">
  {{ product.price }}
{% endfor %}
```

GOOD: paginated, guarded image, escaped text, money filter:

```liquid
{%- paginate collection.products by 24 -%}
  {%- for product in collection.products -%}
    {%- if product.featured_image != blank -%}
      {{ product.featured_image | image_url: width: 1200 | image_tag: widths: '300, 600, 900, 1200', sizes: '(min-width: 750px) 25vw, 50vw' }}
    {%- endif -%}
    <p>{{ product.title | escape }}: {{ product.price | money }}</p>
  {%- else -%}
    <p>{{ 'collections.general.no_matches' | t }}</p>
  {%- endfor -%}
  {{ paginate | default_pagination }}
{%- endpaginate -%}
```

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

## Phones, Tablets, And Desktop

Load [html.md](html.md) and [css.md](css.md) too: theme markup and styles follow
their rules.

- Keep one viewport meta in `layout/theme.liquid`:
  `<meta name="viewport" content="width=device-width, initial-scale=1">`.
- Images: give `image_tag` both `widths` and `sizes`. `srcset` stops at the
  `image_url` width, so set that to the largest entry in `widths`.
- A merchant setting such as column count must still fit a phone: let CSS drop
  columns on narrow screens, or add a separate mobile setting.

## Edge-Case Checklist

Add these rows to the edge-case matrix in
`docs/workflow/edge-case-protocol.md`. Each names an input to test and the
runtime bug it catches.

- A product with no image or only the default variant: hide the picker.
- An empty collection and the last page: give an `{% else %}` state.
- A blank metafield or section setting: show a default, not an empty box.
- A title with quotes, `<`, or `&` inside an attribute or script: use
  `escape` or `json`.
- Two copies of one section on a page: scope IDs and CSS with `section.id`.
- Another locale or currency: no fixed text or `$`; use `t` and money
  filters.
- A `320px` screen with the longest title and price and the highest column
  setting: nothing overflows.

## Verification Gate

Run all applicable gates (if `GATES.md` exists, it replaces this section):

```sh
shopify theme check --fail-level warning
```

If the change shows on screen, also run the
[device check](html.md#device-check) against the `shopify theme dev` preview.

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
