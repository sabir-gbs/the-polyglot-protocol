package main

import (
	"strings"
	"testing"
)

func TestDedupDropsRepeatsInsideTheWindow(t *testing.T) {
	var out strings.Builder
	err := Dedup(strings.NewReader("0 a\n5 a\n10 a\n11 b\n"), &out, 10)
	if err != nil || out.String() != "0 a\n10 a\n11 b\n" {
		t.Fatalf("got %q, %v", out.String(), err)
	}
}
