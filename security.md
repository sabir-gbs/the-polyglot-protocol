# Security Policy

The Polyglot Protocol is documentation and validation tooling for coding agents.
Security issues are still possible if guidance accidentally recommends unsafe
behavior or if scripts mishandle local files.

## Reporting

Report security issues through the repository's GitHub security advisory flow
when available. If advisories are not enabled, open an issue that avoids
including secrets, exploit payloads, or private environment details.

## Scope

In scope:

- Unsafe guidance that could expose secrets, bypass authentication, weaken
  validation, or encourage insecure defaults
- Validator behavior that misses obvious dangerous guidance
- Accidentally committed sensitive project data
- Code under evaluation getting out of the harness's builder sandbox or grading
  jail, beyond the limits listed below

Out of scope:

- Misuse of the guidance in unrelated repositories
- Vulnerabilities in third-party coding agents
- General requests for new language coverage

## Running the Eval Harness

The harness in `scripts/` runs code written by models and, when you grade
someone else's run directory, by strangers. It uses bubblewrap on Linux and
refuses to run submitted code without it unless you set
`POLYGLOT_ALLOW_UNJAILED=1`. The sandbox is not a virtual machine: run code you
have reason to distrust in a disposable one.

Known limits:

- Sandboxed builders share the host network, so they can use your localhost
  services (and, before Linux 6.12, abstract Unix sockets such as the X
  server's).
- There is no memory or CPU cap, except in the `--docker-image` mode.
- Host files outside the hidden folders (the repository, home, temporary
  folders, `/run`, `/mnt`, `/media`, `/srv`) stay readable, such as `/etc` and
  `/opt`.
- `--isolation home` and `cli-native` do not contain the builder.
- A builder holds its provider's key or a copy of its login, and can use or
  spoil it.
- A determined submission can still cheat the hidden tests.
- The OpenCode profile's auditor can read outside the project and reach the web.

[Small-model benchmarks](docs/evals/small-model-benchmarks.md) has the details.

## Handling Sensitive Data

Do not include API keys, tokens, passwords, private keys, customer data, or
machine-specific paths in issues, pull requests, examples, or tests.
