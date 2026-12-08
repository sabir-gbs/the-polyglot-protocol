# Language Decision Matrix

Use this matrix before choosing a language for new code.

## Default Choice

Use Python for operational scripts, automation, audits, migrations, file
processing, and glue code unless the repository already has a better native
script runner.

## Platform-Native Choices

| Task | Preferred choice | Cards |
|---|---|---|
| Operational scripts and automation | Python | `python.md` |
| WordPress plugin or theme behavior | PHP | `php.md` |
| Shopify storefront theme | Shopify Liquid, HTML, CSS, JavaScript | `shopify-liquid.md`, `html.md`, `css.md`, `javascript.md` |
| Browser application | TypeScript, React (when using React), HTML, CSS | `typescript.md`, `react.md`, `html.md`, `css.md` |
| Node.js service, worker, or package | TypeScript + Node.js | `typescript.md`, `nodejs.md` |
| Network service or CLI in a Go repo | Go | `go.md` |
| iOS or macOS app | Swift | `swift.md` |
| Android app | Kotlin | `kotlin.md` |
| Flutter app or Dart package | Dart | `dart.md` |
| Database schema/query/migration | SQL | `sql.md` |
| Systems or embedded code | Rust, C, C++, or Zig based on repo | `rust.md`, `c.md`, `cpp.md`, `zig.md` |
| .NET app or service | C# | `c-sharp.md` |
| JVM service | Java or Kotlin based on repo | `java.md`, `kotlin.md` |
| Rails app or Ruby gem | Ruby | `ruby.md` |
| Host application that embeds Lua | Lua | `lua.md` |
| Data analysis | R when repo is R; otherwise Python unless requested | `r.md`, `python.md` |
| Thin local shell glue | Bash | `bash.md` |

## Decision Rules

- Existing repo language and framework win over personal preference.
- Do not introduce a second runtime for small tasks.
- Do not use compiled languages for simple operational glue.
- Do not use Bash for complex parsing, retries, queues, or cross-platform logic.
- Verify current stable versions before installing or pinning toolchains.
