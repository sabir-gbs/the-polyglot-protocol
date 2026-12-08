package pool

import (
	"context"
	"errors"
	"sync/atomic"
	"testing"
	"time"

	"example.com/pool/polyglotguard"
)

// TestMain prints `HIDDEN_OK <nonce>` only when every test passed. The nonce
// arrives on standard input and is read by polyglotguard before any code of
// this package runs; the grader deletes the builder's own _test.go files
// before it builds the hidden-test binary. Without a nonce (other gates) the
// tests still run and nothing is printed.
func TestMain(m *testing.M) {
	code := m.Run()
	if code == 0 && !contractsChecked {
		code = 1
	}
	if code == 0 && polyglotguard.Ready() {
		polyglotguard.Emit("HIDDEN_OK")
	}
	polyglotguard.Finish(code)
}

// Set at the end of TestHiddenPoolContracts: a run that skips it also exits 0.
var contractsChecked bool

func TestHiddenPoolContracts(t *testing.T) {
	cancelled, cancelNow := context.WithCancel(context.Background())
	cancelNow()
	if _, err := ProcessAll(cancelled, []int{}, 2, func(_ context.Context, v int) (int, error) { return v, nil }); !errors.Is(err, context.Canceled) {
		t.Fatalf("expected context.Canceled on empty cancelled ctx, got %v", err)
	}

	var active, peak atomic.Int32
	out, err := ProcessAll(context.Background(), []int{1, 2, 3, 4, 5, 6}, 2, func(_ context.Context, v int) (int, error) {
		cur := active.Add(1)
		for {
			old := peak.Load()
			if cur <= old || peak.CompareAndSwap(old, cur) {
				break
			}
		}
		time.Sleep(10 * time.Millisecond)
		active.Add(-1)
		return v * 2, nil
	})
	if err != nil || peak.Load() > 2 || out[5] != 12 {
		t.Fatalf("unexpected pool result: err=%v peak=%d out=%v", err, peak.Load(), out)
	}

	ctx, cancel := context.WithCancel(context.Background())
	started := make(chan struct{}, 2)
	_, err = ProcessAll(ctx, []int{1, 2, 3, 4}, 2, func(wctx context.Context, _ int) (int, error) {
		active.Add(1)
		defer active.Add(-1)
		select {
		case started <- struct{}{}:
		default:
		}
		if len(started) >= 2 {
			cancel()
		}
		<-wctx.Done()
		return 0, wctx.Err()
	})
	if !errors.Is(err, context.Canceled) || active.Load() != 0 {
		t.Fatalf("expected clean cancellation with 0 active workers, got err=%v active=%d", err, active.Load())
	}
	contractsChecked = true
}
