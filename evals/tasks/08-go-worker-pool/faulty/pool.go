package pool

import "context"

func ProcessAll[T any, R any](_ context.Context, items []T, _ int, _ func(context.Context, T) (R, error)) ([]R, error) {
	return make([]R, len(items)), nil
}
