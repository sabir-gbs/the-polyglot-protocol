package main

import (
	"bufio"
	"errors"
	"fmt"
	"io"
	"strconv"
	"strings"
)

// maxKey is the longest key accepted, in bytes.
const maxKey = 1 << 20

// Dedup copies events from r to w, dropping an event whose key passed less than
// ttl milliseconds before it. It returns an error that names the first bad line;
// events that passed before it are already written.
func Dedup(r io.Reader, w io.Writer, ttl int64) error {
	out := bufio.NewWriter(w)
	scanner := bufio.NewScanner(r)
	// The default limit is 64 KiB, far below the longest key.
	scanner.Buffer(make([]byte, 64*1024), maxKey+64)
	passed := map[string]int64{}
	var previous int64
	number := 0
	for scanner.Scan() {
		number++
		line := scanner.Text()
		if line == "" {
			continue
		}
		stamp, key, err := parse(line)
		if err == nil && stamp < previous {
			err = errors.New("timestamp went backwards")
		}
		if err != nil {
			return errors.Join(fmt.Errorf("line %d: %w", number, err), out.Flush())
		}
		previous = stamp
		// stamp >= last, so the difference cannot overflow; last+ttl could.
		if last, seen := passed[key]; !seen || stamp-last >= ttl {
			passed[key] = stamp
			if _, err := fmt.Fprintln(out, line); err != nil {
				return err
			}
		}
	}
	if err := scanner.Err(); err != nil {
		return errors.Join(fmt.Errorf("line %d: %w", number+1, err), out.Flush())
	}
	return out.Flush()
}

// parse splits a line into its timestamp and key.
func parse(line string) (int64, string, error) {
	digits, key, found := strings.Cut(line, " ")
	if !found || key == "" || strings.Contains(key, " ") || len(key) > maxKey {
		return 0, "", errors.New(`expected "<timestamp> <key>"`)
	}
	// ParseInt alone would accept a sign.
	if digits == "" || strings.Trim(digits, "0123456789") != "" {
		return 0, "", errors.New("timestamp must be digits")
	}
	stamp, err := strconv.ParseInt(digits, 10, 64)
	if err != nil {
		return 0, "", fmt.Errorf("timestamp: %w", err)
	}
	return stamp, key, nil
}
