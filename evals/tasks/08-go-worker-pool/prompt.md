# Task 08: Go Context-Aware Bounded Worker Pool

## Public Contract
Implement package `pool` in `pool.go` (stdlib only) and tests in `pool_test.go`. Do not modify locked `go.mod` and do not define `TestMain`.
- `func ProcessAll[T any, R any](ctx context.Context, items []T, workers int, fn func(context.Context, T) (R, error)) ([]R, error)`
- Return error if `workers < 1` or `fn == nil`.
- Even when `len(items) == 0`, return `ctx.Err()` if `ctx` is already cancelled.
- Never exceed `workers` concurrent callbacks; preserve input order in returned `[]R`.
- On caller `ctx` cancellation OR first callback error: cancel sibling workers via derived context, wait until ALL started goroutines exit, and return the wrapped error (`%w`) or `ctx.Err()`.
