package main

import (
	"strings"
	"testing"
)

func TestDedup(t *testing.T) {
	cases := []struct {
		name, input, want string
		ttl               int64
		fails             bool
	}{
		{name: "window", input: "0 a\n5 a\n10 a\n11 b\n", want: "0 a\n10 a\n11 b\n", ttl: 10},
		{name: "huge window", input: "5 a\n10 a\n", want: "5 a\n", ttl: 1<<63 - 1},
		{name: "long key", input: "1 " + strings.Repeat("k", 100000), want: "1 " + strings.Repeat("k", 100000) + "\n", ttl: 1},
		{name: "backwards", input: "5 a\n4 b\n", want: "5 a\n", ttl: 1, fails: true},
		{name: "signed", input: "+5 a\n", ttl: 1, fails: true},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			var out strings.Builder
			err := Dedup(strings.NewReader(c.input), &out, c.ttl)
			if (err != nil) != c.fails || out.String() != c.want {
				t.Fatalf("got %d bytes, %v", out.Len(), err)
			}
		})
	}
}
