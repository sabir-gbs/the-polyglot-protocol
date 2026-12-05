# Ruby

Use Ruby for Rails, gems, automation inside Ruby repositories, and projects that
already use Ruby. Prefer Python for cross-repository operational scripts unless
Ruby is the documented project automation path.

## Runtime And Dependency Management

- Use stable Ruby, currently `3.4.9`, unless the project pins another version.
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

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
