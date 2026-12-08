# Ruby

Use Ruby for Rails, gems, automation inside Ruby repositories, and projects that
already use Ruby. Prefer Python for cross-repository operational scripts unless
Ruby is the documented project automation path.

## Runtime And Dependency Management

- Use stable Ruby, currently `4.0.10`, unless the project pins another version.
- Use Bundler and preserve `Gemfile.lock`.
- Follow Rails conventions in Rails applications.

## Tooling

```sh
ruby -v
bundle install
bundle exec rubocop
bundle exec rspec
```

## Generation Rules

Keep public APIs small, avoid monkey patches unless the project already uses
them deliberately, validate inputs, and keep database queries parameterized.

## Source Documentation And Comments

Use YARD-style documentation for public library APIs, gems, service objects,
callbacks, and non-obvious blocks. Document parameters, return values,
exceptions, side effects, and Rails callbacks or metaprogramming. Use comments
for intent and framework workarounds; avoid restating method names.

## Small-Model Failure Traps

| Trap | Why It Fails | Exact Fix |
|---|---|---|
| `Hash.new([])` | Every missing key shares one array | `Hash.new { \|hash, key\| hash[key] = [] }` |
| `rescue Exception` | Also catches Ctrl-C and `exit` | Rescue the specific error class |
| `options[:flag] \|\| true` | An explicit `false` is replaced | `options.fetch(:flag, true)` |
| `text.to_i` on input | `"12abc"` becomes `12` and `"x"` becomes `0` | `Integer(text, 10)`, which raises |
| `and` / `or` in assignments | `x = a or b` assigns `a` | Use `&&` and `\|\|` |

## Idiomatic Code Patterns

```ruby
# BAD: all names share one array and bad numbers become 0
def bad_group(rows)
  groups = Hash.new([])
  rows.each { |name, quantity| groups[name] << quantity.to_i }
  groups
end
```

GOOD:

```ruby
# frozen_string_literal: true

# Groups [name, quantity_text] rows; raises ArgumentError on a bad quantity.
def group_quantities(rows)
  rows.each_with_object({}) do |(name, quantity), groups|
    (groups[name] ||= []) << Integer(quantity, 10)
  end
end
```

## Best Practice Examples

- Bad: rescue `StandardError` and continue silently. Good: rescue expected
  failures, preserve context, and test the failure behavior.
- Bad: add monkey patches for convenience. Good: use small objects, modules, or
  framework extension points with clear scope.
- Bad: hide database queries in views or callbacks. Good: keep persistence,
  domain behavior, and rendering boundaries explicit.

## Project Discovery And Structure

Before generating Ruby, inspect `Gemfile`, lockfile, Rails or gem structure,
autoloading, style config, tests, and database conventions. Preserve Rails
conventions, public APIs, service boundaries, and existing metaprogramming style.

## Design Patterns And Architecture

Prefer plain objects, modules, service objects, query objects, and framework
conventions. Use Strategy, Adapter, Decorator, or Form Object only when they
clarify a real boundary. Avoid excessive metaprogramming and pattern-heavy code
that hides control flow.

## Algorithmic Complexity And Dynamic Programming

Document complexity for enumerable chains, database access, and background jobs.
Prefer `O(n)` passes, hashes/sets, preloading, indexed queries, and bulk
operations over nested loops or N+1 queries. Use dynamic programming only when
state and recurrence are clear and memory is bounded. Avoid allocation-heavy
blocks in hot paths.

## Senior Architecture Decisions

In Rails and Ruby services, use framework job systems and queues for email,
webhooks, imports, fan-out, and retryable integrations. Jobs must be idempotent,
bounded, observable, and safe under duplicate delivery. Prefer transactions and
synchronous service objects when simpler. Avoid callbacks that hide queueing or
cross-service side effects.

## Concurrency Parallelism And Hardware Acceleration

In MRI Ruby, threads help I/O but not CPU-bound Ruby code due to the GVL. Use background jobs, processes, or native extensions for CPU-bound work. Bound job concurrency and database connections. GPU work belongs in external services or native libraries. Add timeouts, idempotency, and observability for all concurrent jobs.

## Edge-Case Checklist

Add these rows to the edge-case matrix in
`docs/workflow/edge-case-protocol.md`. Each names an input to test and the
runtime bug it catches.

- `[]` and `""` are true; `empty?` on `nil` raises.
- `list[10]` returns `nil` and `list[-1]` is the last item; use `fetch` to
  fail loudly.
- `-7 / 2` is `-4`: integer division rounds down.
- Input may be invalid UTF-8: check `valid_encoding?`.
- A `return` inside `ensure` swallows the exception.
- Floats for money drift: use integer cents or `BigDecimal`.

## Verification Gate

Run all applicable gates (if `GATES.md` exists, it replaces this section):

```sh
git ls-files -z '*.rb' | xargs -0 -r -n1 ruby -wc
bundle exec rubocop
bundle exec rspec
```

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
