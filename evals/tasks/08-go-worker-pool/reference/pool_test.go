package pool

import (
	"context"
	"testing"
)

func TestInvalidWorkers(t *testing.T) {
	_, err := ProcessAll(context.Background(), []int{1}, 0, func(_ context.Context, v int) (int, error) { return v, nil })
	if err == nil {
		t.Fatal("expected error for workers=0")
	}
}
