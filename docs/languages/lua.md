# Lua

Use Lua for embedded scripting, Neovim plugins, game engines, or repositories
that already use Lua. Use the host application's Lua version when embedded.

## Runtime

- Use stable Lua, currently `5.5.1`, for standalone new code.
- Preserve LuaJIT or host-pinned versions when the runtime embeds Lua.
- Avoid globals unless the host API requires them.

## Tooling

```sh
lua -v
stylua .
busted
```

## Generation Rules

Keep modules explicit, validate table shapes at boundaries, avoid mutating
shared tables unexpectedly, and document host APIs. Use local variables by
default and tests for parser or configuration behavior.

## Source Documentation And Comments

Document module purpose, host application APIs, table shapes, expected globals,
and side effects. Use EmmyLua-style annotations when the project supports them.
Comment metatables, coroutine behavior, mutation of shared tables, and embedded
runtime assumptions; avoid comments that restate simple assignments.

## Small-Model Failure Traps

| Trap | Why It Fails | Exact Fix |
|---|---|---|
| A missing `local` | Creates a global shared by every module | Declare `local`; run `luacheck` |
| `#t` on a table with holes | The result is any border, not the item count | Keep your own `n`, or use `table.pack` |
| `cond and value or default` | Gives `default` when `value` is `false` or `nil` | Write an `if` |
| Searching text that holds `.`, `%`, or `-` | They are pattern characters | `s:find(needle, 1, true)` |
| Printing `pairs` output as is | The order is not defined | Collect the keys and sort them |

## Idiomatic Code Patterns

```lua
-- BAD: leaks a global and accepts any value as a port
function bad_port(cfg)
  port = cfg.port or 8080
  return port
end
```

GOOD:

```lua
local M = {}

--- Returns the configured port, or nil and a message.
function M.port(cfg)
  local port = cfg.port
  if port == nil then
    return 8080
  end
  if type(port) ~= "number" or port % 1 ~= 0 or port < 1 or port > 65535 then
    return nil, "port must be an integer from 1 to 65535"
  end
  return port
end

return M
```

## Best Practice Examples

- Bad: rely on implicit globals. Good: use `local`, strict linting, and explicit
  module exports.
- Bad: return mixed shapes from a function. Good: keep return contracts stable,
  document nil/error behavior, and test callers.
- Bad: parse complex config with ad hoc string matching. Good: use a known data
  format or a small validated parser with failure messages.

## Project Discovery And Structure

Before generating Lua, inspect host runtime, Lua/LuaJIT version, module loader,
plugin structure, global API, formatter, tests, and performance constraints.
Preserve module return style, table conventions, and host lifecycle hooks.

## Design Patterns And Architecture

Use tables, closures, metatables, and small modules as the primary architecture.
Use Prototype or Adapter patterns only when they match host APIs. Avoid class
frameworks, deep metatable chains, and allocation-heavy abstractions in tight
loops.

## Algorithmic Complexity And Dynamic Programming

State complexity for table-heavy algorithms. Prefer `O(n)` table iteration,
lookup tables, and precomputed state over nested loops. Use dynamic programming
only when table state remains bounded and the host runtime can tolerate the
memory. Avoid allocation-heavy closures, metatable dispatch, and string
concatenation in tight loops.

## Senior Architecture Decisions

Respect the host application's architecture. Do not invent brokers, schedulers,
or queue systems inside embedded Lua unless the host provides that extension
point. Use host events, timers, and callbacks with bounded work, clear cleanup,
and idempotent handlers. Move durable background processing to the host service
or an external system.

## Concurrency Parallelism And Hardware Acceleration

Follow the host runtime. Lua coroutines are cooperative, not CPU parallelism. Use host-provided threads, jobs, timers, or async APIs instead of inventing concurrency primitives. Keep callbacks short and bounded. Use GPU only through the host engine or native extensions, and only for workloads the host is built to accelerate.

## Edge-Case Checklist

Add these rows to the edge-case matrix in
`docs/workflow/edge-case-protocol.md`. Each names an input to test and the
runtime bug it catches.

- A `nil` in the middle of a list: `ipairs` stops there.
- `0` and `""` are true; only `nil` and `false` are false.
- `t[0]` is not part of the array: lists start at `1`.
- Only the last call in a list keeps all its return values: `f(g(), 1)`
  passes one value from `g`.
- `error` can raise a table, so a `pcall` caller must not assume a string.
- Lua 5.1 and LuaJIT lack `table.unpack` and `//`: test the host version.

## Verification Gate

Run all applicable gates (if `GATES.md` exists, it replaces this section):

```sh
git ls-files -z '*.lua' | xargs -0 -r luac -p
luacheck .
stylua --check .
busted
```

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
