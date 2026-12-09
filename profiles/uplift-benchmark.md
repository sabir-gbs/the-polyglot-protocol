# Uplift Benchmark Profile

The model stack for the protocol uplift benchmark (see
`protocol-uplift-benchmark-design.md` in the repository's workflow archive). This
profile is for benchmark runs from a full checkout. A low-end builder writes
each task with and without the protocol. Two auditors from different families
review each blinded pair, and a judge merges their reviews. Model identifiers
live only in this file.

```json
{
  "name": "uplift-benchmark",
  "harnesses": {
    "claude-builder": {
      "command": "python3 {repo_root}/scripts/claude-trial-agent.py --model {model} --effort medium",
      "roles": ["worker"]
    },
    "codex-high": {
      "command": "codex exec --ignore-user-config -m {model} -c model_reasoning_effort=high -c 'default_permissions=\"review\"' -c 'permissions.review.filesystem={\":minimal\"=\"read\",\":workspace_roots\"={\".\"=\"read\"}}' -c 'shell_environment_policy.inherit=\"core\"' --ephemeral --skip-git-repo-check --json -C {workdir} -o {output_file} - < {prompt_file}",
      "roles": ["auditor_a"]
    },
    "claude-high": {
      "command": "claude -p --model {model} --effort high --tools Read,Glob,Grep --setting-sources project --strict-mcp-config --disable-slash-commands --no-session-persistence --output-format json < {prompt_file}",
      "roles": ["auditor_b"]
    },
    "claude-medium": {
      "command": "claude -p --model {model} --effort medium --tools Read,Glob,Grep --setting-sources project --strict-mcp-config --disable-slash-commands --no-session-persistence --output-format json < {prompt_file}",
      "roles": ["orchestrator"]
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
    "orchestrator": {"harness": "claude-medium", "model": "claude-fable-5-2"},
    "auditor_a": {"harness": "codex-high", "model": "gpt-6.2-sol"},
    "auditor_b": {"harness": "claude-high", "model": "claude-opus-5-5"},
    "worker": {"harness": "claude-builder", "model": "claude-haiku-5-5"}
  },
  "verified_on": "2026-12-05",
  "sources": [
    "https://platform.claude.com/docs/en/about-claude/models/overview",
    "claude -p --help and codex exec --help flags checked on the reference machine on 2026-12-05, without a model call"
  ]
}
```

## Roles

| Benchmark role | Profile role | Harness | Settings |
|---|---|---|---|
| Builder | `worker` | `claude-builder` | effort `medium`, writes inside its workspace |
| sol auditor | `auditor_a` | `codex-high` | reasoning `high`, reads only its work folder |
| opus auditor | `auditor_b` | `claude-high` | effort `high`, read-only tools |
| Judge | `orchestrator` | `claude-medium` | effort `medium`, read-only tools |

The two auditors come from different families, so the review runs in `full`
independence. The judge's agreement tags `sol-only` and `opus-only` name
`auditor_a` and `auditor_b`.

## Command Placeholders

`{model}` is the model identifier from `fallback`. The builder command runs
in its trial workspace, so it names the adapter as
`{repo_root}/scripts/claude-trial-agent.py`; `scripts/run-trial.py` fills
`{repo_root}` with the repository root and `{model}` with `--model-id`. `{prompt_file}` is the file
holding the rendered review prompt, fed on standard input. `{output_file}` is
where Codex writes its final answer (`-o`); Claude Code prints a JSON object
whose `result` field holds the answer. `{workdir}` is a private copy of the
blinded pair (folders `A/` and `B/`) in the system temp directory, outside any
repository, so no project instructions leak into the review.
The review script (`review-pairs.py`) runs every review command with
`{workdir}` as its working directory.

Claude Code reports `total_cost_usd` per call. Codex reports token counts only,
so the review script requires its per-Mtok prices on the command line,
estimates its cost from them, and marks that cost as estimated. Cached
input is billed at the input price unless `--codex-usd-per-mtok-cached` gives
its own price. A call whose
cost cannot be determined is charged a fixed ceiling (`--unknown-call-usd`).
