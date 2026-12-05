# PHP

Use PHP for WordPress, Laravel, Symfony, Composer packages, and repositories
that already use PHP. Use Python for operational scripts unless the project has
documented PHP automation.

## Runtime And Package Management

- Use supported PHP releases; latest verified release is `8.5.6`.
- Use Composer and preserve `composer.lock`.
- Follow WordPress Coding Standards in WordPress projects.

## Tooling

```sh
php -v
composer install
composer test
vendor/bin/phpunit
vendor/bin/phpcs
```

## Generation Rules

Use strict types when compatible, parameterized database access, escaped output,
nonce/capability checks in WordPress, and explicit validation for request data.
Never interpolate untrusted input into SQL, shell commands, or HTML.

## Source Documentation And Comments

Use PHPDoc for public classes, functions, methods, hooks, filters, complex array
shapes, and APIs where native types are insufficient. In WordPress, document
hook names, expected arguments, capability checks, and escaping assumptions. Use
comments for security-sensitive behavior; avoid restating obvious PHP syntax.

## Best Practice Examples

- Bad: concatenate SQL, HTML, or shell strings with user input. Good: use
  parameterized queries, escaping APIs, and validated command arguments.
- Bad: mix routing, database writes, and rendering in one file. Good: keep
  request validation, domain logic, persistence, and templates separate.
- Bad: add dynamic properties or loose arrays for domain data. Good: use typed
  DTOs, value objects, or documented associative shapes.

## Project Discovery And Structure

Before generating PHP, inspect `composer.json`, framework or WordPress
structure, autoloading, coding standards, tests, hooks, database access, and
template conventions. Preserve namespaces, plugin/theme layout, service
registration, and escaping/validation patterns.

## Design Patterns And Architecture

Use framework-native controllers, services, middleware, events, and dependency
injection where present. In WordPress, prefer hooks, small service classes, and
clear capability boundaries. Avoid generic enterprise patterns when procedural
theme or plugin conventions are clearer and faster.

## Algorithmic Complexity And Dynamic Programming

Document complexity for collection processing, database loops, and request
handlers. Prefer `O(n)` passes, associative-array indexes, database indexes, and
bulk queries over nested PHP loops or N+1 queries. Use dynamic programming only
for real overlapping subproblems and keep memory bounded for web requests.
Explain unavoidable non-linear work.

## Senior Architecture Decisions

For WordPress and PHP apps, prefer platform hooks, cron, framework jobs, and
database transactions before adding brokers. Use queues for slow email, media,
webhooks, imports, and retryable integrations. Consumers must be idempotent,
bounded, observable, and protected from duplicate delivery. Avoid long work in
web requests and prevent N+1 database behavior.

## Concurrency Parallelism And Hardware Acceleration

Keep web requests short and avoid manual threading in PHP. Use queues, cron, framework workers, or process managers for background and parallel work. Bound worker concurrency and make jobs idempotent. Use database and cache concurrency controls explicitly. GPU work should run in external services or CLI workers, not ordinary request handlers.

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
