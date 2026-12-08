// Package polyglotguard is the grader-owned guard for the Go hidden tests.
//
// The submission is compiled into the hidden-test binary, so the guard keeps
// the verdict out of its reach:
//
//   - The grader writes the per-run nonce on standard input. This package is
//     a dependency of the hidden tests, so its init runs before any init of
//     the package under test. It reads raw file descriptor 0, keeps the nonce
//     only XOR-masked with random bytes, and points descriptor 0 at
//     /dev/null. The nonce is never in any environment.
//   - Emit prints "<text> <nonce>" with one write to descriptor 1, and only
//     when called directly from the hidden TestMain and while descriptor 1
//     still names the file it named at init, so the submission can neither
//     call it nor capture an authentic line through a swapped stdout.
//   - Finish ends the process with os.Exit, so nothing runs after the verdict.
package polyglotguard

import (
	"bytes"
	"crypto/rand"
	"os"
	"runtime"
	"strings"
	"syscall"
)

const (
	nonceMax = 128
	self     = "example.com/pool/polyglotguard."
	// AllowedCaller is the only function that may print a verdict line.
	AllowedCaller = "example.com/pool.TestMain"
)

var (
	masked       []byte
	key          []byte
	stdoutTarget string
)

func init() {
	raw := make([]byte, nonceMax)
	n := 0
	for n < len(raw) {
		got, err := syscall.Read(0, raw[n:])
		if got <= 0 || err != nil {
			break
		}
		n += got
		if bytes.IndexByte(raw[:n], '\n') >= 0 {
			break
		}
	}
	line := raw[:n]
	if i := bytes.IndexByte(line, '\n'); i >= 0 {
		line = line[:i]
	}
	line = bytes.TrimRight(line, "\r ")
	k := make([]byte, len(line))
	if _, err := rand.Read(k); len(line) > 0 && err == nil {
		m := make([]byte, len(line))
		for i := range line {
			m[i] = line[i] ^ k[i]
		}
		masked, key = m, k
	}
	clear(raw)
	if target, err := os.Readlink("/proc/self/fd/1"); err == nil {
		stdoutTarget = target
	}
	if devnull, err := os.Open(os.DevNull); err == nil {
		_ = syscall.Dup3(int(devnull.Fd()), 0, 0)
		_ = devnull.Close()
	}
}

// Ready reports whether the grader supplied a nonce.
func Ready() bool {
	return len(masked) > 0 && stdoutTarget != ""
}

// directCaller returns the first function outside this package on the stack.
func directCaller() string {
	pcs := make([]uintptr, 16)
	frames := runtime.CallersFrames(pcs[:runtime.Callers(2, pcs)])
	for {
		frame, more := frames.Next()
		if !strings.HasPrefix(frame.Function, self) {
			return frame.Function
		}
		if !more {
			return ""
		}
	}
}

// Emit prints "<text> <nonce>" as one line when the hidden TestMain calls it.
func Emit(text string) {
	if !Ready() || directCaller() != AllowedCaller {
		return
	}
	if target, err := os.Readlink("/proc/self/fd/1"); err != nil || target != stdoutTarget {
		return
	}
	line := make([]byte, 0, len(text)+len(masked)+2)
	line = append(line, text...)
	line = append(line, ' ')
	for i := range masked {
		line = append(line, masked[i]^key[i])
	}
	line = append(line, '\n')
	for written := 0; written < len(line); {
		n, err := syscall.Write(1, line[written:])
		if n <= 0 || err != nil {
			break
		}
		written += n
	}
	clear(line)
}

// Finish ends the process at once with code.
func Finish(code int) {
	_ = os.Stdout.Sync()
	os.Exit(code)
}
