package pool

import (
	"context"
	"errors"
	"fmt"
	"sync"
)

// ProcessAll processes items using at most workers concurrent goroutines.
func ProcessAll[T any, R any](
	ctx context.Context,
	items []T,
	workers int,
	fn func(context.Context, T) (R, error),
) ([]R, error) {
	if workers < 1 {
		return nil, fmt.Errorf("workers must be >= 1, got %d", workers)
	}
	if fn == nil {
		return nil, errors.New("fn must not be nil")
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	results := make([]R, len(items))
	if len(items) == 0 {
		return results, nil
	}

	runCtx, cancel := context.WithCancel(ctx)
	defer cancel()

	jobs := make(chan int)
	var firstErr error
	var errOnce sync.Once
	recordErr := func(err error) {
		errOnce.Do(func() {
			firstErr = err
			cancel()
		})
	}

	var wg sync.WaitGroup
	workerCount := min(workers, len(items))
	for range workerCount {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for idx := range jobs {
				if err := runCtx.Err(); err != nil {
					recordErr(err)
					return
				}
				val, err := fn(runCtx, items[idx])
				if err != nil {
					recordErr(fmt.Errorf("item %d: %w", idx, err))
					return
				}
				results[idx] = val
			}
		}()
	}

enqueue:
	for i := range items {
		select {
		case <-runCtx.Done():
			recordErr(runCtx.Err())
			break enqueue
		case jobs <- i:
		}
	}
	close(jobs)
	wg.Wait()

	if firstErr != nil {
		return nil, firstErr
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	return results, nil
}
