# Default Profile

The default stack: Claude Code as the orchestrator session, with Codex and a
second Claude model as independent auditors. Model identifiers live only in
this file.

```json
{
  "name": "default",
  "harnesses": {
    "claude-code": {
      "command": "claude -p --model {model} --tools Read,Glob,Grep --strict-mcp-config --setting-sources project --disable-slash-commands --no-session-persistence < {prompt_file}",
      "roles": ["orchestrator", "auditor_b", "worker"]
    },
    "codex": {
      "command": "codex exec --ignore-user-config --ephemeral -c 'default_permissions=\"review\"' -c 'permissions.review.filesystem={\":minimal\"=\"read\",\":workspace_roots\"={\".\"=\"read\"}}' -c 'shell_environment_policy.inherit=\"core\"' --skip-git-repo-check -m {model} --output-last-message {output_file} \"$(cat {prompt_file})\"",
      "roles": ["auditor_a"]
    }
  },
  "constraints": {
    "allowed_providers": [],
    "max_cost_per_mtok": null,
    "licence_policy": "any",
    "local_only": false
  },
  "pins": {},
  "fallback": {
    "orchestrator": {"harness": "claude-code", "model": "claude-sonnet-5-5"},
    "auditor_a": {"harness": "codex", "model": "gpt-6.2-sol"},
    "auditor_b": {"harness": "claude-code", "model": "claude-opus-5-5"},
    "worker": {"harness": "claude-code", "model": "claude-haiku-5-5"}
  },
  "verified_on": "2026-12-07",
  "sources": [
    "https://platform.claude.com/docs/en/about-claude/models/overview",
    "claude -p --help (2.1.337) and codex exec --help (0.174.0) flags checked on the reference machine on 2026-12-07, without a model call",
    "codex model catalog (models_cache.json, fetched 2026-12-07) lists gpt-6.2-sol as the newest sol model"
  ]
}
```

Auditor A and Auditor B come from different families (OpenAI and Anthropic), so
this profile runs the gate in `full` independence.

Every role here is read-only and isolated. Claude Code gets an allowlist of
read tools (`--tools Read,Glob,Grep`), no MCP servers (`--strict-mcp-config`),
project settings only, no skills or slash commands, and no saved session; the
worker returns its answer as text. Codex runs without the user's `config.toml`
(so without user MCP servers), saves no session, and uses a `review` permission
profile: it can read the folder it runs in and the system's own files, writes
nothing, and passes only core environment variables to its commands. Do not
swap this for `--sandbox read-only`, which can read every file on the host.
`scripts/validate-workspace.py` rejects a `claude -p` command that drops any of
these flags.

Command placeholders: `{model}` is the model identifier from `fallback` or
`pins`, `{prompt_file}` is the path of the file holding the role prompt, and
`{output_file}` is the path where the harness writes its final answer (used by
Codex through `--output-last-message`; Claude Code prints the answer to stdout).
