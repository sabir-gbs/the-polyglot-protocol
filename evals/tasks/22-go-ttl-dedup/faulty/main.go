// Command dedup drops repeated event keys inside a time window.
package main

import (
	"flag"
	"fmt"
	"os"
)

func main() {
	os.Exit(run(os.Args[1:]))
}

// run parses the arguments and returns the process exit code.
func run(args []string) int {
	flags := flag.NewFlagSet("dedup", flag.ContinueOnError)
	flags.SetOutput(os.Stderr)
	ttl := flags.Int64("ttl", 0, "window in milliseconds (required, positive)")
	if err := flags.Parse(args); err != nil {
		return 2
	}
	if flags.NArg() != 0 || *ttl <= 0 {
		fmt.Fprintln(os.Stderr, "usage: dedup -ttl <positive milliseconds>")
		return 2
	}
	if err := Dedup(os.Stdin, os.Stdout, *ttl); err != nil {
		fmt.Fprintln(os.Stderr, err)
		return 1
	}
	return 0
}
