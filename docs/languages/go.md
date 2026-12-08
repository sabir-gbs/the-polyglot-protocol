# Go

Use Go for services, CLIs, networking tools, and repositories that already use
Go. Prefer Python for operational scripts unless Go is already the project
automation standard.

## Runtime And Modules

- Use current stable Go (`1.26+`); preserve `go.mod`, module paths, and
  `internal/` package boundaries.
- Keep `go.mod` and `go.sum` tidy (`go mod tidy`).
- Note: `go test -race` requires `CGO_ENABLED=1` and a C compiler.

## Tooling

```sh
go version
files=$(gofmt -l .) && test -z "$files"
go vet ./...
go test -race ./...
go install golang.org/x/vuln/cmd/govulncheck@v1.10.0
govulncheck ./...
```

## Generation Rules

Handle and wrap every error explicitly (`fmt.Errorf("...: %w", err)`), pass
`context.Context` as the first parameter for I/O and cancellation, avoid
package-level mutable state, and keep interfaces small at the consumer side.

## Source Documentation And Comments

Use Go doc comments starting with the identifier name for every exported
package, type, function, method, and constant. Document context cancellation,
error semantics, and concurrency safety.

## Small-Model Failure Traps

| Trap | Why It Fails | Exact Fix |
|---|---|---|
| `test -z "$(gofmt -l .)"` | Exits `0` silently if `gofmt` is missing | Run `files=$(gofmt -l .) && test -z "$files"` |
| `io.LimitReader(r, max)` without overflow check | Silently truncates oversized bodies and returns success | Read `max+1` bytes and return an error when `len(data) > max` |
| Ignoring errors (`_ = f.Close()`, `_ = json.Unmarshal(...)`) | Silent data corruption & failures | Check and wrap every error |
| Launching goroutines with no exit condition | Goroutine & memory leaks forever | Pass `ctx`, use stdlib `sync.WaitGroup` + semaphore channel (or `golang.org/x/sync/errgroup` if in `go.mod`) |
| `http.Get(url)` with default client | Zero timeout hangs forever in production | Enforce `context.WithTimeout` + `&http.Client{Timeout: ...}` |
| Unclosed `resp.Body` or `defer` inside a loop | Leaks TCP connections & FDs until function exits | `defer resp.Body.Close()` in a helper immediately after `err == nil` |
| Concurrent `map` reads/writes without lock | Runtime fatal panic (uncatchable) | Protect with `sync.Mutex`/`sync.RWMutex` and run `go test -race` |

## Idiomatic Code Patterns

```go
// BAD: no timeout, unclosed body, silent truncation, ignored errors
func badFetch(url string) []byte {
	resp, _ := http.Get(url)
	data, _ := io.ReadAll(resp.Body)
	return data
}

// GOOD: enforced timeout, bounded read rejecting overflow, deferred close, wrapped errors
package fetch

import (
	"context"
	"fmt"
	"io"
	"math"
	"net/http"
	"time"
)

// FetchBody retrieves up to maxBytes from url with an enforced deadline.
func FetchBody(ctx context.Context, client *http.Client, url string, maxBytes int64, timeout time.Duration) ([]byte, error) {
	if maxBytes < 0 || maxBytes == math.MaxInt64 {
		return nil, fmt.Errorf("maxBytes out of valid range: %d", maxBytes)
	}
	ctx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()

	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return nil, fmt.Errorf("build request for %s: %w", url, err)
	}
	resp, err := client.Do(req)
	if err != nil {
		return nil, fmt.Errorf("execute request for %s: %w", url, err)
	}
	defer resp.Body.Close()

	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return nil, fmt.Errorf("unexpected status %d for %s", resp.StatusCode, url)
	}
	data, err := io.ReadAll(io.LimitReader(resp.Body, maxBytes+1))
	if err != nil {
		return nil, fmt.Errorf("read response body for %s: %w", url, err)
	}
	if int64(len(data)) > maxBytes {
		return nil, fmt.Errorf("response body exceeded limit of %d bytes", maxBytes)
	}
	return data, nil
}
```

## Best Practice Examples

- Bad: ignore returned errors with `_`. Good: wrap with `%w` and test error
  branches using `errors.Is`/`errors.As`.
- Bad: start goroutines without shutdown. Good: propagate `ctx`, bound worker
  counts with a stdlib semaphore channel + `sync.WaitGroup`, and run `go test -race ./...`.
- Bad: define fat producer-side interfaces upfront. Good: define small
  1–3 method interfaces where consumed.

## Project Discovery And Structure

Inspect `go.mod`, `cmd/`, `internal/`, existing error/logging conventions
(`log/slog`), linter config (`.golangci.yml`), and table tests before editing.

## Design Patterns And Architecture

Prefer plain functions, explicit structs, composition, and small consumer
interfaces. Use constructor functions accepting explicit dependencies rather
than global singletons or DI frameworks.

## Algorithmic Complexity And Dynamic Programming

State complexity for non-trivial algorithms. Preallocate slices/maps with
`make([]T, 0, n)` when size is known, stream large payloads via `io.Reader`,
and benchmark hot loops with `go test -bench`.

## Senior Architecture Decisions

Bound goroutine pools, channel capacities, HTTP server timeouts (`ReadHeaderTimeout`,
`ReadTimeout`, `WriteTimeout`, `IdleTimeout`), and DB pools. Keep queue
consumers idempotent with dead-letter handling.

## Concurrency Parallelism And Hardware Acceleration

Use goroutines + `context.Context` + bounded semaphores/worker pools for
concurrent work. Always run `go test -race ./...` (requires cgo + C compiler)
to prove zero data races.

## Edge-Case Checklist

Add these rows to the edge-case matrix in
`docs/workflow/edge-case-protocol.md`. Each names an input to test and the
runtime bug it catches.

- A write to a nil map: panics. A nil slice is safe for `len` and `append`,
  but JSON encodes it as `null`, not `[]`.
- `"héllo"`: `len` counts bytes and `s[i]` is a byte; `range` yields runes.
- `math.MaxInt64 + 1`: integers wrap silently; check bounds before math.
- A closed channel: receive returns the zero value; send and double `close`
  panic.
- A cancelled `context`: every goroutine exits; test for leaks and run
  `go test -race`.
- Output built from a map: iteration order is random; sort keys first.
- Parsers: fuzz with `go test -fuzz=FuzzName -fuzztime=10s`. Coverage:
  `go test -coverprofile=cover.out ./...`.

## Verification Gate

Run all applicable gates (if `GATES.md` exists, it replaces this section):

```sh
files=$(gofmt -l .) && test -z "$files"
go vet ./...
go test -race ./...
```

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
