# OpenCode Open-Weight Profile

An example fallback for users running OpenCode with open-weight models. The
resolver replaces it when discovery works. Almost every benchmark figure behind
these choices is vendor-reported; only the DeepSWE leaderboard is independent.

Licence notes: Kimi K3, GLM-5.3, and MiniMax-M3 carry licences with revenue or
commercial-use conditions. Set `licence_policy` to `permissive` or
`commercial-ok` if that matters to you.

```json
{
  "name": "opencode-open-weights",
  "harnesses": {
    "opencode": {
      "command": "opencode run --agent {agent} --model {model} \"$(cat {prompt_file})\"",
      "roles": ["orchestrator", "auditor_a", "auditor_b", "worker"],
      "agents": {
        "orchestrator": "build",
        "auditor_a": "polyglot-auditor",
        "auditor_b": "polyglot-auditor",
        "worker": "polyglot-worker"
      }
    }
  },
  "constraints": {
    "allowed_providers": ["opencode-go", "opencode", "openrouter", "ollama"],
    "max_cost_per_mtok": null,
    "licence_policy": "any",
    "local_only": false
  },
  "pins": {},
  "fallback": {
    "orchestrator": {"harness": "opencode", "model": "opencode-go/glm-5.3"},
    "auditor_a": {"harness": "opencode", "model": "opencode-go/kimi-k3"},
    "auditor_b": {"harness": "opencode", "model": "opencode-go/deepseek-v4.1-flash"},
    "worker": {"harness": "opencode", "model": "opencode-go/mimo-v2.6-flash"}
  },
  "verified_on": "2026-12-07",
  "sources": [
    "https://opencode.ai/docs/agents/",
    "https://opencode.ai/docs/go/",
    "https://models.dev/api.json",
    "https://deepswe.datacurve.ai/",
    "models.dev lists opencode-go/glm-5.3, kimi-k3, deepseek-v4.1-flash, and mimo-v2.6-flash on 2026-12-07; opencode run --help (v2.4.5) checked the same day"
  ]
}
```

Scripted auditors must use agents with `mode: "all"`, not `subagent`, or
`opencode run --agent` silently falls back to the default agent and loses its
read-only permissions. Auditor A and Auditor B come from different families
(Moonshot and DeepSeek), so this profile runs in `full` independence.

Command placeholders: `{model}` is the model identifier from `fallback` or
`pins`, `{prompt_file}` is the path of the file holding the role prompt, and
`{agent}` is the OpenCode agent for the role, taken from the harness entry's
`agents` map. The command omits `--format json` because that flag prints raw
JSON events instead of the final answer.

## Agents to define in opencode.json

The `polyglot-auditor` and `polyglot-worker` agents do not exist until you
define them. Put this under the `agent` key in `~/.config/opencode/opencode.json`
or in the project `opencode.json`:

```json
{
  "agent": {
    "polyglot-auditor": {
      "description": "Read-only auditor for The Polyglot Protocol gate",
      "mode": "all",
      "permission": { "edit": "deny", "bash": "deny", "task": "deny", "webfetch": "allow", "websearch": "allow" }
    },
    "polyglot-worker": {
      "description": "Read-only worker for The Polyglot Protocol gate",
      "mode": "all",
      "permission": { "edit": "deny", "bash": "deny", "task": "deny", "webfetch": "deny", "websearch": "deny" }
    }
  }
}
```

`mode: "all"` is required for `opencode run --agent`. The `websearch` tool
needs the `opencode` or `opencode-go` provider, or `OPENCODE_ENABLE_EXA=1`.

**Risk: the auditor can send your files out.** It reads code you may not trust,
it can read outside the project (OpenCode allows `external_directory` by
default), and it has web access. Instructions planted in that code could make
it put a file's contents into a web request. To review untrusted code, set
`webfetch` and `websearch` to `"deny"` for `polyglot-auditor` and add
`"external_directory": "deny"`, or run OpenCode in a container that holds only
the project.
