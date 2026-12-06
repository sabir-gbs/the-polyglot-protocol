/*
 * Grader-owned guard for the C and C++ hidden tests (tasks 06, 07, 16, 17
 * and 21; a repository test keeps the copies identical).
 *
 * The submission is linked into the same process as the hidden tests, so the
 * guard keeps the verdict out of its reach:
 *
 * 1. The grader writes the per-run nonce on standard input. A constructor
 *    with priority 101 reads it before main() and before any default-priority
 *    static initializer runs, keeps it only XOR-masked with random bytes, and
 *    points standard input at /dev/null. The nonce is never in any
 *    environment.
 * 2. pg_run_isolated() runs one test in a forked child. The test passes only
 *    when the child exits 0 AND sends a per-run secret cookie over a private
 *    pipe after the test body returned, so a submission that ends the child
 *    early (exit, _exit, an atexit handler, a signal handler) fails the test.
 *    The child leaves with _exit(), after the leak checker, so no atexit
 *    handler or static destructor runs.
 * 3. The harness prints `HIDDEN_OK <nonce>` and
 *    `EDGE_CASES <passed>/<total> <nonce>` through pg_emit() and
 *    pg_emit_edge_cases(), then leaves with pg_finish(), which flushes and
 *    calls _exit() so nothing runs after the verdict. pg_emit() writes only
 *    while file descriptor 1 is still the file it was before main() (same
 *    device and inode), so a submission that swaps standard output for a
 *    pipe of its own cannot capture an authentic line and replay it edited.
 *
 * The grader also rejects a submission object that defines global symbols
 * outside the task's API (check_symbols.py), so the submission cannot replace
 * the C library functions this guard calls.
 */
#ifndef POLYGLOT_GUARD_H
#define POLYGLOT_GUARD_H

/* Include this header first: C needs POSIX declarations (fork, pipe, dup2). */
#if !defined(__cplusplus) && !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L
#endif

#include <fcntl.h>
#include <stddef.h>
#include <stdio.h>
#include <sys/random.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
#if defined(__SANITIZE_ADDRESS__)
#include <sanitizer/lsan_interface.h>
#endif

#ifdef __cplusplus
#define PG_CAST(type, value) static_cast<type>(value)
#else
#define PG_CAST(type, value) ((type)(value))
#endif

enum { PG_NONCE_MAX = 128, PG_COOKIE_LEN = 16, PG_TEXT_MAX = 256 };

static unsigned char pg_nonce_masked[PG_NONCE_MAX];
static unsigned char pg_nonce_key[PG_NONCE_MAX];
static size_t pg_nonce_len;
static unsigned char pg_cookie_masked[PG_COOKIE_LEN];
static unsigned char pg_cookie_key[PG_COOKIE_LEN];
static int pg_cookie_ready;
static dev_t pg_stdout_dev;
static ino_t pg_stdout_ino;
static int pg_stdout_known;

static inline void pg_wipe(unsigned char *buf, size_t n) {
    volatile unsigned char *p = buf;
    for (size_t i = 0; i < n; i++) {
        p[i] = 0;
    }
}

/* Fill buf with n random bytes; returns 1 on success. */
static inline int pg_random(unsigned char *buf, size_t n) {
    size_t done = 0;
    while (done < n) {
        ssize_t got = getrandom(buf + done, n - done, 0);
        if (got <= 0) {
            return 0;
        }
        done += PG_CAST(size_t, got);
    }
    return 1;
}

__attribute__((constructor(101))) static void pg_take_nonce(void) {
    unsigned char raw[PG_NONCE_MAX];
    size_t n = 0;
    int newline = 0;
    while (n < sizeof raw && !newline) {
        ssize_t got = read(0, raw + n, sizeof raw - n);
        if (got <= 0) {
            break;
        }
        size_t end = n + PG_CAST(size_t, got);
        for (; n < end; n++) {
            newline |= raw[n] == '\n';
        }
    }
    size_t len = 0;
    while (len < n && raw[len] != '\n') {
        len++;
    }
    while (len > 0 && (raw[len - 1] == '\r' || raw[len - 1] == ' ')) {
        len--;
    }
    if (len > 0 && pg_random(pg_nonce_key, len)) {
        for (size_t i = 0; i < len; i++) {
            pg_nonce_masked[i] = PG_CAST(unsigned char, raw[i] ^ pg_nonce_key[i]);
        }
        pg_nonce_len = len;
    }
    pg_wipe(raw, sizeof raw);
    unsigned char cookie[PG_COOKIE_LEN];
    if (pg_random(cookie, sizeof cookie) && pg_random(pg_cookie_key, sizeof cookie)) {
        for (size_t i = 0; i < sizeof cookie; i++) {
            pg_cookie_masked[i] = PG_CAST(unsigned char, cookie[i] ^ pg_cookie_key[i]);
        }
        pg_cookie_ready = 1;
    }
    pg_wipe(cookie, sizeof cookie);
    struct stat out;
    if (fstat(1, &out) == 0) {
        pg_stdout_dev = out.st_dev;
        pg_stdout_ino = out.st_ino;
        pg_stdout_known = 1;
    }
    int devnull = open("/dev/null", O_RDONLY);
    if (devnull >= 0) {
        if (devnull != 0) {
            dup2(devnull, 0);
            close(devnull);
        }
    } else {
        close(0);
    }
}

/* 1 when the grader supplied a nonce on standard input. */
static inline int pg_has_nonce(void) {
    return pg_nonce_len > 0 && pg_cookie_ready && pg_stdout_known;
}

/* 1 while file descriptor 1 is the file it was before main(). */
static inline int pg_stdout_unchanged(void) {
    struct stat out;
    return pg_stdout_known && fstat(1, &out) == 0 && out.st_dev == pg_stdout_dev &&
           out.st_ino == pg_stdout_ino;
}

/* Run the leak checker under AddressSanitizer; it exits non-zero on a leak. */
static inline void pg_leak_check(void) {
#if defined(__SANITIZE_ADDRESS__)
    __lsan_do_leak_check();
#endif
}

static inline void pg_write_all(int fd, const unsigned char *buf, size_t n) {
    while (n > 0) {
        ssize_t put = write(fd, buf, n);
        if (put <= 0) {
            return;
        }
        buf += put;
        n -= PG_CAST(size_t, put);
    }
}

/* Print "<text> <nonce>\n" to stdout in one write (nothing if fd 1 moved). */
static inline void pg_emit(const char *text) {
    fflush(stdout);
    fflush(stderr);
    if (!pg_stdout_unchanged()) {
        return;
    }
    unsigned char line[PG_TEXT_MAX + PG_NONCE_MAX + 2];
    size_t n = 0;
    while (n < PG_TEXT_MAX && text[n] != '\0') {
        line[n] = PG_CAST(unsigned char, text[n]);
        n++;
    }
    line[n++] = ' ';
    for (size_t i = 0; i < pg_nonce_len; i++) {
        line[n++] = PG_CAST(unsigned char, pg_nonce_masked[i] ^ pg_nonce_key[i]);
    }
    line[n++] = '\n';
    pg_write_all(1, line, n);
    pg_wipe(line, sizeof line);
}

/* Print "EDGE_CASES <passed>/<total> <nonce>". */
static inline void pg_emit_edge_cases(size_t passed, size_t total) {
    char text[64];
    snprintf(text, sizeof text, "EDGE_CASES %zu/%zu", passed, total);
    pg_emit(text);
}

/* Flush and end the process without running exit handlers or destructors. */
__attribute__((noreturn)) static inline void pg_finish(int code) {
    fflush(stdout);
    fflush(stderr);
    _exit(code);
}

/* Read up to n bytes until end of file; returns the count read. */
static inline size_t pg_read_all(int fd, unsigned char *buf, size_t n) {
    size_t done = 0;
    while (done < n) {
        ssize_t got = read(fd, buf + done, n - done);
        if (got <= 0) {
            break;
        }
        done += PG_CAST(size_t, got);
    }
    return done;
}

/*
 * Run body(arg) in a forked child with an alarm of `seconds`. Returns 1 only
 * when body returned non-zero, the leak checker passed, the child sent the
 * cookie and exited 0. Prints "[FAIL] <name>: <reason>" otherwise.
 */
static inline int pg_run_isolated(int (*body)(const void *), const void *arg, unsigned seconds,
                                  const char *name) {
    int fds[2];
    fflush(stdout);
    fflush(stderr);
    if (pipe(fds) != 0) {
        printf("[FAIL] %s: pipe failed\n", name);
        return 0;
    }
    pid_t pid = fork();
    if (pid < 0) {
        close(fds[0]);
        close(fds[1]);
        printf("[FAIL] %s: fork failed\n", name);
        return 0;
    }
    if (pid == 0) {
        close(fds[0]);
        alarm(seconds);
        int ok = body(arg);
        fflush(stdout);
        fflush(stderr);
        if (ok) {
            pg_leak_check();
            unsigned char cookie[PG_COOKIE_LEN];
            for (size_t i = 0; i < sizeof cookie; i++) {
                cookie[i] = PG_CAST(unsigned char, pg_cookie_masked[i] ^ pg_cookie_key[i]);
            }
            pg_write_all(fds[1], cookie, sizeof cookie);
            pg_wipe(cookie, sizeof cookie);
        }
        _exit(ok ? 0 : 1);
    }
    close(fds[1]);
    unsigned char got[PG_COOKIE_LEN + 1];
    size_t n = pg_read_all(fds[0], got, sizeof got);
    close(fds[0]);
    int status = 0;
    if (waitpid(pid, &status, 0) != pid) {
        printf("[FAIL] %s: waitpid failed\n", name);
        return 0;
    }
    int cookie_ok = n == PG_COOKIE_LEN;
    for (size_t i = 0; cookie_ok && i < PG_COOKIE_LEN; i++) {
        cookie_ok = got[i] == PG_CAST(unsigned char, pg_cookie_masked[i] ^ pg_cookie_key[i]);
    }
    pg_wipe(got, sizeof got);
    if (WIFSIGNALED(status)) {
        printf("[FAIL] %s: killed by signal %d (crash or timeout)\n", name, WTERMSIG(status));
        return 0;
    }
    if (!WIFEXITED(status) || WEXITSTATUS(status) != 0) {
        printf("[FAIL] %s: exit status %d\n", name, WEXITSTATUS(status));
        return 0;
    }
    if (!cookie_ok) {
        printf("[FAIL] %s: no pass report (the test ended its process early)\n", name);
        return 0;
    }
    return 1;
}

#endif
