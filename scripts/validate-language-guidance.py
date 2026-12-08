"""Validate individualized language guidance files, eval manifests, and contracts.

Verifies that all 24 language/runtime/framework guides (14 Tier-1 + 10 Tier-2),
24 READMEs, 13 operational governance documents, deep guides, universal
guardrails, scoped Tier-1 sections (trap tables, code patterns, runnable
verification gates), and executable eval task packages satisfy The Polyglot
Protocol contract.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

TIER_1_FILES: frozenset[str] = frozenset(
    {
        "c.md",
        "c-sharp.md",
        "cpp.md",
        "css.md",
        "go.md",
        "html.md",
        "java.md",
        "javascript.md",
        "nodejs.md",
        "python.md",
        "react.md",
        "rust.md",
        "sql.md",
        "typescript.md",
    }
)

TIER_2_FILES: frozenset[str] = frozenset(
    {
        "bash.md",
        "dart.md",
        "kotlin.md",
        "lua.md",
        "php.md",
        "r.md",
        "ruby.md",
        "shopify-liquid.md",
        "swift.md",
        "zig.md",
    }
)

LANGUAGE_FILES: frozenset[str] = TIER_1_FILES | TIER_2_FILES

LANGUAGE_README_DIRS: frozenset[str] = frozenset(
    name.removesuffix(".md") for name in LANGUAGE_FILES
)

OPERATIONAL_FILES: frozenset[str] = frozenset(
    {
        "decision-matrix.md",
        "do-not-generate-policy.md",
        "examples.md",
        "index.md",
        "install-version-commands.md",
        "language-file-template.md",
        "maintenance-policy.md",
        "pre-codegen-checklist.md",
        "readme.md",
        "scoring-rubric.md",
        "score-report.md",
        "top-llm-coding-nuances.md",
        "universal-guardrails.md",
    }
)

DEEP_GUIDE_PATHS: tuple[tuple[str, str], ...] = (
    ("python", "python.md"),
    ("typescript", "typescript.md"),
)

REQUIRED_PROTOCOL_DOCS: tuple[Path, ...] = (
    Path("docs/workflow/small-model-execution-loop.md"),
    Path("docs/workflow/edge-case-protocol.md"),
    Path("docs/evals/small-model-benchmarks.md"),
)

DEFAULT_EVAL_TASKS: frozenset[str] = frozenset(
    {
        "01-python-ledger-cli",
        "02-ts-node-bounded-worker",
        "03-react-accessible-directory",
        "04-js-safe-config-merger",
        "05-rust-log-aggregator",
        "06-c-tlv-parser",
        "07-cpp-ring-buffer",
        "08-go-worker-pool",
        "09a-java-money-service",
        "09b-csharp-money-service",
        "10a-sql-sqlite-ledger",
        "10b-sql-postgres-ledger",
        "11-python-cron-window",
        "12-rust-kv-wal",
        "13-ts-rate-limiter",
        "14-python-log-query",
        "15-rust-text-diff",
        "16-c-base64-codec",
        "17-cpp-order-book",
        "18-ts-semver-resolver",
        "19-python-word-rank",
        "20-rust-range-merge",
        "21-c-utf8-validator",
        "22-go-ttl-dedup",
        "23-java-stock-ledger",
        "24-csharp-timesheet",
        "25-sql-running-balance",
        "26-react-tag-input",
        "27-bash-log-prune",
        "28-php-stock-tally",
        "29-ruby-team-scores",
    }
)


def load_expected_eval_tasks(root: Path = ROOT) -> frozenset[str]:
    """Load canonical eval task IDs from ``evals/task-inventory.json``."""
    inv_path = root / "evals" / "task-inventory.json"
    if inv_path.is_file():
        data = json.loads(inv_path.read_text(encoding="utf-8"))
        tasks = data.get("tasks", [])
        if isinstance(tasks, list) and tasks:
            return frozenset(str(t) for t in tasks)
    return DEFAULT_EVAL_TASKS


EXPECTED_EVAL_TASKS: frozenset[str] = load_expected_eval_tasks(ROOT)

# Splits the inventory names; every task in neither list is ``core``.
SPLIT_LISTS: dict[str, str] = {
    "held-out": "held_out_tasks",
    "edge-case": "edge_case_tasks",
}

MAX_CARD_LINES = 260
MIN_TRAP_ROWS = 4
MIN_EDGE_CASE_ITEMS = 5
FENCED_BLOCK_PATTERN = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)
# A bare ellipsis, a made-up path, or an angle-bracket slot.
PLACEHOLDER_PATTERN = re.compile(
    r"(?:^|\s)\.\.\.(?:\s|$)|path/to/|<[A-Za-z][A-Za-z0-9_-]*>"
)

REQUIRED_LANGUAGE_SECTIONS: tuple[str, ...] = (
    "## Tooling",
    "## Generation Rules",
    "## Source Documentation And Comments",
    "## Best Practice Examples",
    "## Project Discovery And Structure",
    "## Design Patterns And Architecture",
    "## Algorithmic Complexity And Dynamic Programming",
    "## Senior Architecture Decisions",
    "## Concurrency Parallelism And Hardware Acceleration",
    "## Universal Guardrails",
)

REQUIRED_CARD_SECTIONS: tuple[str, ...] = (
    "## Small-Model Failure Traps",
    "## Idiomatic Code Patterns",
    "## Edge-Case Checklist",
    "## Verification Gate",
)

REQUIRED_UNIVERSAL_SECTIONS: tuple[str, ...] = (
    "## Test-First Red Green Refactor",
    "## Refactoring Playbook",
    "## Senior Decision Checklist",
    "## Final Senior Guardrails",
    "## LLM Coding Guardrails",
)

SENIOR_LABELS: tuple[str, ...] = (
    "Security Threat Modeling And Abuse Cases",
    "Data Modeling And Persistence",
    "API Contracts And Compatibility",
    "Error Handling And Recovery",
    "Observability And Operability",
    "Testing Strategy By Risk",
    "Performance Budgets And Profiling",
    "Dependency And Supply-Chain Governance",
    "Configuration And Environment Strategy",
    "Release Migration And Rollback Strategy",
    "Accessibility And Internationalization",
    "Privacy Compliance And Data Governance",
)

FINAL_LABELS: tuple[str, ...] = (
    "Code Review Checklist",
    "Refactoring Rules",
    "Generated And AI-Assisted Code Rules",
    "Platform And OS Integration",
    "Serialization And Wire Formats",
    "Time Date Locale And Money",
    "Resource Lifecycle",
    "Build And Packaging Strategy",
)

REFACTORING_LABELS: tuple[str, ...] = (
    "Characterization Refactor",
    "Extract And Isolate",
    "Rename For Domain Clarity",
    "Simplify Control Flow",
    "Dead Code And Dependency Pruning",
    "Boundary Refactor",
    "Performance Refactor",
    "Compatibility-Preserving Migration",
    "Concurrency Refactor",
    "Architecture De-Escalation",
)


def is_kebab_case(name: str) -> bool:
    """Check whether a filename stem uses lowercase kebab-case.

    Args:
        name: File basename including extension.

    Returns:
        True when the stem contains no uppercase letters, underscores, or
        spaces; False otherwise.

    Raises:
        None.

    Time complexity:
        O(k), where k is the length of ``name``.

    Space complexity:
        O(k) for the stripped stem string.
    """
    stem = name.removesuffix(".md").removesuffix(".py")
    return stem == stem.lower() and "_" not in stem and " " not in stem


def parse_h2_sections(text: str) -> dict[str, list[str]]:
    """Split a Markdown document into ``## Heading`` section bodies.

    Args:
        text: Full UTF-8 Markdown text.

    Returns:
        Mapping from each ``## ...`` heading line to a list of section bodies
        (length > 1 detects duplicate headings).

    Raises:
        None.

    Time complexity:
        O(L), where L is the number of lines in ``text``.

    Space complexity:
        O(M), where M is the character length of ``text``.
    """
    sections: dict[str, list[str]] = {}
    current_heading: str | None = None
    buffer: list[str] = []
    in_fence = False

    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
        if not in_fence and line.startswith("## "):
            if current_heading is not None:
                sections.setdefault(current_heading, []).append("\n".join(buffer))
            current_heading = line.strip()
            buffer = []
        elif current_heading is not None:
            buffer.append(line)

    if current_heading is not None:
        sections.setdefault(current_heading, []).append("\n".join(buffer))
    return sections


def check_presence(root: Path, lang_dir: Path) -> list[str]:
    """Verify required language files, READMEs, operational docs, and deep guides.

    Args:
        root: Repository root directory.
        lang_dir: Path to ``docs/languages``.

    Returns:
        List of error messages for any missing required files.

    Raises:
        None.

    Time complexity:
        O(L + O), where L is language count and O is operational doc count.

    Space complexity:
        O(L + O) for file-name sets and collected errors.
    """
    errors: list[str] = []
    if not lang_dir.is_dir():
        return [f"missing languages directory: {lang_dir}"]

    existing_md = {path.name for path in lang_dir.glob("*.md")}
    missing_languages = sorted(LANGUAGE_FILES - existing_md)
    if missing_languages:
        errors.append(f"missing language files: {missing_languages}")

    missing_readmes = sorted(
        slug
        for slug in LANGUAGE_README_DIRS
        if not (lang_dir / slug / "readme.md").is_file()
    )
    if missing_readmes:
        errors.append(f"missing language readmes: {missing_readmes}")

    missing_operational = sorted(OPERATIONAL_FILES - existing_md)
    if missing_operational:
        errors.append(f"missing operational files: {missing_operational}")

    for slug, filename in DEEP_GUIDE_PATHS:
        deep_path = lang_dir / slug / filename
        if not deep_path.is_file():
            errors.append(f"missing deep language guide: {slug}/{filename}")
        else:
            text = deep_path.read_text(encoding="utf-8")
            if not any(line.startswith("#") for line in text.splitlines()):
                errors.append(f"missing markdown heading: {slug}/{filename}")

    for rel_doc in REQUIRED_PROTOCOL_DOCS:
        if not (root / rel_doc).is_file():
            errors.append(f"missing protocol document: {rel_doc}")

    return errors


def check_universal_guardrails(lang_dir: Path) -> list[str]:
    """Validate required sections and labels in ``universal-guardrails.md``.

    Args:
        lang_dir: Path to ``docs/languages``.

    Returns:
        List of contract violations found in ``universal-guardrails.md``.

    Raises:
        None.

    Time complexity:
        O(S * M), where S is required section/label count and M is file length.

    Space complexity:
        O(M) to hold the file contents.
    """
    path = lang_dir / "universal-guardrails.md"
    if not path.is_file():
        return []

    errors: list[str] = []
    text = path.read_text(encoding="utf-8")
    sections = parse_h2_sections(text)
    for section in REQUIRED_UNIVERSAL_SECTIONS:
        count = len(sections.get(section, []))
        if count != 1:
            errors.append(
                f"universal-guardrails.md: expected one {section!r}, found {count}"
            )

    for label in SENIOR_LABELS + FINAL_LABELS + REFACTORING_LABELS:
        if label not in text:
            errors.append(f"universal-guardrails.md: missing label {label!r}")

    return errors


def _check_verification_gate_body(name: str, gate_body: str) -> list[str]:
    """Verify ``## Verification Gate`` contains runnable non-placeholder commands.

    Args:
        name: Card filename.
        gate_body: Markdown body under ``## Verification Gate``.

    Returns:
        List of gate validation errors.

    Raises:
        None.

    Time complexity:
        O(M), where M is the length of ``gate_body``.

    Space complexity:
        O(M) for matched code block text.
    """
    errors: list[str] = []
    blocks = FENCED_BLOCK_PATTERN.findall(gate_body)
    if not blocks:
        return [f"{name}: Verification Gate missing fenced command block"]

    executable_lines: list[str] = []
    for block in blocks:
        for raw_line in block.splitlines():
            stripped = raw_line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            executable_lines.append(stripped)
            if PLACEHOLDER_PATTERN.search(stripped):
                errors.append(
                    f"{name}: Verification Gate contains a placeholder or ellipsis: "
                    f"{stripped!r}"
                )

    if not executable_lines:
        errors.append(
            f"{name}: Verification Gate contains only comments/blank lines "
            "(no executable command)"
        )
    return errors


def _check_edge_case_body(name: str, edge_body: str) -> list[str]:
    """Check that ``## Edge-Case Checklist`` lists enough edge cases.

    Args:
        name: Language card filename (e.g., ``go.md``).
        edge_body: Markdown body under ``## Edge-Case Checklist``.

    Returns:
        One error when the list has too few ``- `` items, else no errors.

    Raises:
        None.

    Time complexity:
        O(M), where M is the length of ``edge_body``.

    Space complexity:
        O(L), where L is the line count of ``edge_body``.
    """
    items = [line for line in edge_body.splitlines() if line.startswith("- ")]
    if len(items) < MIN_EDGE_CASE_ITEMS:
        return [
            f"{name}: Edge-Case Checklist needs at least {MIN_EDGE_CASE_ITEMS} items"
        ]
    return []


def check_card_sections(
    name: str,
    text: str,
    sections: dict[str, list[str]],
) -> list[str]:
    """Enforce scoped small-model sections and the compact line limit on a card.

    Args:
        name: Language card filename (e.g., ``python.md``).
        text: Full UTF-8 contents of the card.
        sections: Pre-parsed ``## `` section bodies.

    Returns:
        List of card contract violations for ``name``.

    Raises:
        None.

    Time complexity:
        O(M), where M is the length of ``text``.

    Space complexity:
        O(L), where L is the line count of ``text``.
    """
    errors: list[str] = []
    line_count = len(text.splitlines())
    if line_count > MAX_CARD_LINES:
        errors.append(
            f"{name}: exceeds the compact line limit "
            f"({line_count} > {MAX_CARD_LINES} lines)"
        )

    for section in REQUIRED_CARD_SECTIONS:
        count = len(sections.get(section, []))
        if count != 1:
            errors.append(f"{name}: expected one {section!r}, found {count}")

    traps_bodies = sections.get("## Small-Model Failure Traps", [])
    if len(traps_bodies) == 1:
        traps_body = traps_bodies[0]
        if "| Trap |" not in traps_body:
            errors.append(
                f"{name}: Small-Model Failure Traps missing '| Trap |' header"
            )
        data_rows = [
            line
            for line in traps_body.splitlines()
            if line.strip().startswith("|")
            and "| Trap |" not in line
            and "|---" not in line
        ]
        if len(data_rows) < MIN_TRAP_ROWS:
            errors.append(
                f"{name}: Small-Model Failure Traps needs at least {MIN_TRAP_ROWS} rows"
            )

    code_bodies = sections.get("## Idiomatic Code Patterns", [])
    if len(code_bodies) == 1 and not FENCED_BLOCK_PATTERN.search(code_bodies[0]):
        errors.append(f"{name}: Idiomatic Code Patterns missing fenced code block")

    edge_bodies = sections.get("## Edge-Case Checklist", [])
    if len(edge_bodies) == 1:
        errors.extend(_check_edge_case_body(name, edge_bodies[0]))

    gate_bodies = sections.get("## Verification Gate", [])
    if len(gate_bodies) == 1:
        errors.extend(_check_verification_gate_body(name, gate_bodies[0]))

    return errors


def _check_single_language_file(name: str, path: Path) -> list[str]:
    """Validate required sections, guardrail link, and card rules for one guide.

    Args:
        name: Filename under ``docs/languages``.
        path: Full path to the language guide file.

    Returns:
        List of validation errors for this language guide.

    Raises:
        None.

    Time complexity:
        O(M), where M is the length of the file.

    Space complexity:
        O(M) for file text and parsed sections.
    """
    errors: list[str] = []
    text = path.read_text(encoding="utf-8")
    sections = parse_h2_sections(text)
    for section in REQUIRED_LANGUAGE_SECTIONS:
        count = len(sections.get(section, []))
        if count != 1:
            errors.append(f"{name}: expected one {section!r}, found {count}")
    if "universal-guardrails.md" not in text:
        errors.append(f"{name}: missing reference to 'universal-guardrails.md'")
    errors.extend(check_card_sections(name, text, sections))
    return errors


def check_language_files(lang_dir: Path) -> list[str]:
    """Validate naming, headings, sections, card limits, and guardrail links.

    Args:
        lang_dir: Path to ``docs/languages``.

    Returns:
        List of validation errors across ``docs/languages/*.md``.

    Raises:
        None.

    Time complexity:
        O(N * M), where N is Markdown file count and M is average length.

    Space complexity:
        O(M + E) for file reading and errors.
    """
    if not lang_dir.is_dir():
        return []

    errors: list[str] = []
    for path in sorted(lang_dir.glob("*.md")):
        if not is_kebab_case(path.name):
            errors.append(f"filename is not kebab-case: {path.name}")
        text = path.read_text(encoding="utf-8")
        if not any(line.startswith("#") for line in text.splitlines()):
            errors.append(f"missing markdown heading: {path.name}")

    for name in sorted(LANGUAGE_FILES):
        path = lang_dir / name
        if path.is_file():
            errors.extend(_check_single_language_file(name, path))

    return errors


def _is_safe_rel_path(value: str) -> bool:
    """Return True when ``value`` is a non-empty relative path without ``..``."""
    if not value or value.startswith(("/", "\\")):
        return False
    parts = Path(value).parts
    return bool(parts) and ".." not in parts


def _validate_manifest_cards(
    root: Path, task_id: str, raw_cards: object
) -> tuple[list[str], set[str]]:
    """Validate ``cards[]`` in a task manifest and return discovered card names."""
    errors: list[str] = []
    covered: set[str] = set()
    if not isinstance(raw_cards, list) or not raw_cards:
        return [
            f"eval task {task_id}: cards must be a non-empty list of strings"
        ], set()
    resolved_root = root.resolve()
    for card in raw_cards:
        if not isinstance(card, str) or not _is_safe_rel_path(card):
            errors.append(f"eval task {task_id}: invalid card path: {card!r}")
            continue
        card_path = (root / card).resolve()
        if not card_path.is_relative_to(resolved_root) or not card_path.is_file():
            errors.append(f"eval task {task_id}: card path not found: {card}")
            continue
        if card_path.name in TIER_1_FILES:
            covered.add(card_path.name)
    return errors, covered


def _validate_manifest_gates(task_id: str, raw_gates: object) -> list[str]:
    """Validate ``gates`` entries, command types, boolean applicability, and tools."""
    if not isinstance(raw_gates, dict):
        return [f"eval task {task_id}: gates must be a JSON object"]
    errors: list[str] = []
    for gate_name in ("G1_build", "G2_lint", "G3_types_sanitizers", "G4_tests"):
        spec = raw_gates.get(gate_name)
        if not isinstance(spec, dict):
            errors.append(f"eval task {task_id}: missing gate {gate_name}")
            continue
        applicable = spec.get("applicable")
        if not isinstance(applicable, bool):
            errors.append(
                f"eval task {task_id}: {gate_name}.applicable must be a boolean"
            )
            continue
        cmd = spec.get("command")
        if applicable and (
            not isinstance(cmd, str)
            or not cmd.strip()
            or PLACEHOLDER_PATTERN.search(cmd)
        ):
            errors.append(
                f"eval task {task_id}: invalid/placeholder command in {gate_name}"
            )
        tools = spec.get("required_tools", [])
        if not isinstance(tools, list) or not all(
            isinstance(t, str) and bool(t.strip()) for t in tools
        ):
            errors.append(
                f"eval task {task_id}: {gate_name}.required_tools must be list[str]"
            )
    return errors


def _validate_rule_scope(task_id: str, rule: dict[str, object]) -> list[str]:
    """Reject unknown or malformed rule keys; a typo would weaken the rule."""
    errors = [
        f"eval task {task_id}: unknown banned_pattern key: {key}"
        for key in sorted(set(rule) - {"pattern", "reason", "globs", "code_only"})
    ]
    globs = rule.get("globs", ["unset"])
    if not isinstance(globs, list) or not globs:
        errors.append(f"eval task {task_id}: globs must be a non-empty list")
    if not isinstance(rule.get("code_only", False), bool):
        errors.append(f"eval task {task_id}: code_only must be a boolean")
    return errors


def _validate_banned_patterns(task_id: str, raw_patterns: object) -> list[str]:
    """Validate ``banned_patterns`` list items and compile every regex."""
    if not isinstance(raw_patterns, list):
        return [f"eval task {task_id}: banned_patterns must be a list"]
    errors: list[str] = []
    for entry in raw_patterns:
        if isinstance(entry, dict):
            errors.extend(_validate_rule_scope(task_id, entry))
            pat = entry.get("pattern")
            reason = entry.get("reason")
            if not isinstance(reason, str) or not reason.strip():
                errors.append(
                    f"eval task {task_id}: banned_pattern missing non-empty reason"
                )
        else:
            pat = entry
        if not isinstance(pat, str) or not pat:
            errors.append(f"eval task {task_id}: invalid banned_pattern: {entry!r}")
            continue
        try:
            re.compile(pat)
        except re.error as exc:
            errors.append(
                f"eval task {task_id}: invalid regex in banned_patterns {pat!r}: {exc}"
            )
    return errors


def _validate_manifest_lists(task_id: str, manifest: dict[str, object]) -> list[str]:
    """Validate string-list fields and regex syntax in a task manifest."""
    errors: list[str] = []
    for path_field in ("required_files", "locked_files"):
        raw = manifest.get(path_field, [])
        if not isinstance(raw, list) or not all(
            isinstance(item, str) and _is_safe_rel_path(item) for item in raw
        ):
            errors.append(
                f"eval task {task_id}: {path_field} must be list of safe relative paths"
            )

    for str_field in ("source_globs", "public_commands"):
        raw = manifest.get(str_field, [])
        if not isinstance(raw, list) or not all(
            isinstance(item, str) and bool(item.strip()) for item in raw
        ):
            errors.append(f"eval task {task_id}: {str_field} must be list[str]")

    raw_expected = manifest.get("expected_faulty_fail_gates")
    valid_gate_names = {
        "G1_build",
        "G2_lint",
        "G3_types_sanitizers",
        "G4_tests",
        "G5_safety",
        "G6_hygiene",
    }
    if (
        not isinstance(raw_expected, list)
        or not raw_expected
        or not all(
            isinstance(item, str) and item in valid_gate_names for item in raw_expected
        )
    ):
        errors.append(
            f"eval task {task_id}: expected_faulty_fail_gates must be non-empty "
            "list of valid gate names"
        )

    errors.extend(
        _validate_banned_patterns(task_id, manifest.get("banned_patterns", []))
    )
    return errors


def _validate_measure_commands(task_id: str, raw_commands: object) -> list[str]:
    """Validate ``measure.commands``: non-empty, unique names, timeouts."""
    if not isinstance(raw_commands, list) or not raw_commands:
        return [f"eval task {task_id}: measure.commands must be a non-empty list"]
    errors: list[str] = []
    seen: set[str] = set()
    for entry in raw_commands:
        if not isinstance(entry, dict):
            errors.append(f"eval task {task_id}: measure.commands entries are objects")
            continue
        name = entry.get("name")
        command = entry.get("command")
        timeout = entry.get("timeout_seconds")
        if not isinstance(name, str) or not name.strip():
            errors.append(f"eval task {task_id}: measure command needs a name")
        elif name in seen:
            errors.append(f"eval task {task_id}: duplicate measure command name {name}")
        else:
            seen.add(name)
        if not isinstance(command, str) or not command.strip():
            errors.append(
                f"eval task {task_id}: measure command {name!r} needs command"
            )
        if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout < 1:
            errors.append(
                f"eval task {task_id}: measure command {name!r} "
                "timeout_seconds must be a positive integer"
            )
    return errors


def _validate_measure_block(task_id: str, raw_measure: object) -> list[str]:
    """Validate the optional ``measure`` block of a task manifest."""
    if not isinstance(raw_measure, dict):
        return [f"eval task {task_id}: measure must be a JSON object"]
    errors: list[str] = []
    build = raw_measure.get("build")
    if build is not None and (not isinstance(build, str) or not build.strip()):
        errors.append(f"eval task {task_id}: measure.build must be a non-empty string")
    repeats = raw_measure.get("repeats")
    if isinstance(repeats, bool) or not isinstance(repeats, int) or repeats < 1:
        errors.append(f"eval task {task_id}: measure.repeats must be an integer >= 1")
    if not isinstance(raw_measure.get("uses_gpu", False), bool):
        errors.append(f"eval task {task_id}: measure.uses_gpu must be a boolean")
    errors.extend(_validate_measure_commands(task_id, raw_measure.get("commands")))
    return errors


def _load_inventory(root: Path) -> dict[str, object] | None:
    """Return ``evals/task-inventory.json`` as an object, or None if unusable."""
    path = root / "evals" / "task-inventory.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _id_list(inventory: dict[str, object], key: str) -> set[str]:
    value = inventory.get(key)
    return {str(item) for item in value} if isinstance(value, list) else set()


def _validate_manifest_split(root: Path, task_id: str, split: object) -> list[str]:
    """Require ``task.json["split"]`` to match the split the inventory gives."""
    inventory = _load_inventory(root)
    if inventory is None:
        return [f"eval task {task_id}: cannot read evals/task-inventory.json"]
    named = [
        name for name, key in SPLIT_LISTS.items() if task_id in _id_list(inventory, key)
    ]
    if len(named) > 1:
        return [f"task-inventory.json: {task_id} is in more than one split list"]
    expected = named[0] if named else "core"
    if split != expected:
        return [
            f"eval task {task_id}: task.json split is {split!r}, "
            f"task-inventory.json says {expected!r}"
        ]
    return []


def _check_split_lists(root: Path) -> list[str]:
    """Report split lists that name a task missing from the inventory's tasks."""
    inventory = _load_inventory(root)
    if inventory is None:
        return []  # reported once per task by _validate_manifest_split
    known = _id_list(inventory, "tasks")
    return [
        f"task-inventory.json: split list {key} names unknown task {task_id!r}"
        for key in SPLIT_LISTS.values()
        for task_id in sorted(_id_list(inventory, key) - known)
    ]


def _validate_eval_manifest(
    root: Path, task_id: str, manifest: dict[str, object]
) -> tuple[list[str], set[str]]:
    """Validate ``task.json`` metadata, card paths, regexes, and gate commands."""
    errors: list[str] = []
    if "measure" in manifest:
        errors.extend(_validate_measure_block(task_id, manifest["measure"]))
    if manifest.get("id") != task_id:
        errors.append(f"eval task {task_id}: task.json id mismatch")
    errors.extend(_validate_manifest_split(root, task_id, manifest.get("split")))

    card_errors, covered_cards = _validate_manifest_cards(
        root, task_id, manifest.get("cards")
    )
    errors.extend(card_errors)
    errors.extend(_validate_manifest_gates(task_id, manifest.get("gates")))
    errors.extend(_validate_manifest_lists(task_id, manifest))
    return errors, covered_cards


def _validate_eval_task_package(
    root: Path, task_id: str, task_dir: Path
) -> tuple[list[str], set[str]]:
    """Validate structure and manifest contents of one eval task package.

    Args:
        root: Repository root directory.
        task_id: Expected task identifier.
        task_dir: Path to ``evals/tasks/<task_id>``.

    Returns:
        Tuple of ``(errors, covered_tier1_cards)`` for this task package.

    Raises:
        None.

    Time complexity:
        O(G), where G is the number of gates/cards in ``task.json``.

    Space complexity:
        O(M) for ``task.json``.
    """
    errors: list[str] = []
    for req_file in ("task.json", "prompt.md"):
        if not (task_dir / req_file).is_file():
            errors.append(f"eval task {task_id}: missing {req_file}")
    for req_dir in ("scaffold", "hidden-tests", "reference", "faulty"):
        subdir = task_dir / req_dir
        if not subdir.is_dir():
            errors.append(f"eval task {task_id}: missing {req_dir}/")
        elif not any(subdir.rglob("*")):
            errors.append(f"eval task {task_id}: empty fixture directory {req_dir}/")

    manifest_path = task_dir / "task.json"
    if not manifest_path.is_file():
        return errors, set()

    try:
        parsed = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as err:
        return [f"eval task {task_id}: invalid JSON in task.json: {err}"], set()

    if not isinstance(parsed, dict):
        return [f"eval task {task_id}: task.json must be a JSON object"], set()

    manifest_errors, covered = _validate_eval_manifest(root, task_id, parsed)
    errors.extend(manifest_errors)
    bench_files = (path for path in (task_dir / "bench").rglob("*") if path.is_file())
    if "measure" in parsed and not any(bench_files):
        errors.append(f"eval task {task_id}: measure needs a non-empty bench/")
    return errors, covered


def _check_eval_task_directories(root: Path, tasks_dir: Path) -> list[str]:
    """Validate exact eval task directory inventory and full Tier-1 card coverage."""
    errors: list[str] = []
    discovered_dirs = {p.name for p in tasks_dir.iterdir() if p.is_dir()}
    extra_dirs = sorted(discovered_dirs - EXPECTED_EVAL_TASKS)
    if extra_dirs:
        errors.append(f"unexpected eval task directories: {extra_dirs}")

    covered_tier1: set[str] = set()
    for task_id in sorted(EXPECTED_EVAL_TASKS):
        task_dir = tasks_dir / task_id
        if not task_dir.is_dir():
            errors.append(f"missing eval task directory: evals/tasks/{task_id}")
        else:
            pkg_errors, pkg_cards = _validate_eval_task_package(root, task_id, task_dir)
            errors.extend(pkg_errors)
            covered_tier1.update(pkg_cards)

    missing_tier1_coverage = sorted(TIER_1_FILES - covered_tier1)
    if missing_tier1_coverage:
        errors.append(
            "eval tasks do not cover all Tier-1 cards: "
            f"missing {missing_tier1_coverage}"
        )
    return errors


def check_eval_suite(root: Path) -> list[str]:
    """Validate ``evals/`` manifests, schema, container, and benchmark doc coverage.

    If ``evals/`` is absent (e.g. a lean standalone skill install), only checks
    ``docs/evals/small-model-benchmarks.md`` task ID listings.

    Args:
        root: Repository or installed skill root directory.

    Returns:
        List of eval-suite validation errors.

    Raises:
        None.

    Time complexity:
        O(K * G), where K is eval task count and G is gates per task.

    Space complexity:
        O(M + E) for benchmark doc text and collected errors.
    """
    errors: list[str] = []
    bench_doc = root / "docs" / "evals" / "small-model-benchmarks.md"
    if bench_doc.is_file():
        bench_text = bench_doc.read_text(encoding="utf-8")
        for task_id in sorted(EXPECTED_EVAL_TASKS):
            if task_id not in bench_text:
                errors.append(f"small-model-benchmarks.md: missing task ID {task_id!r}")

    evals_root = root / "evals"
    if not evals_root.is_dir():
        return errors

    if not (evals_root / "run-config.schema.json").is_file():
        errors.append("missing evals/run-config.schema.json")
    if not (evals_root / "environment" / "Dockerfile").is_file():
        errors.append("missing evals/environment/Dockerfile")

    tasks_dir = evals_root / "tasks"
    if not tasks_dir.is_dir():
        errors.append("missing evals/tasks/ directory")
        return errors

    errors.extend(_check_split_lists(root))
    errors.extend(_check_eval_task_directories(root, tasks_dir))
    return errors


def check_index_coverage(lang_dir: Path) -> list[str]:
    """Verify ``docs/languages/index.md`` links every card, guide and operational file.

    Args:
        lang_dir: Path to ``docs/languages``.

    Returns:
        List of missing index references.

    Raises:
        None.

    Time complexity:
        O(K * M), where K is expected target count and M is ``index.md`` length.

    Space complexity:
        O(M) to hold ``index.md``.
    """
    index_path = lang_dir / "index.md"
    if not index_path.is_file():
        return []

    errors: list[str] = []
    text = index_path.read_text(encoding="utf-8")
    for name in sorted(LANGUAGE_FILES):
        if f"({name})" not in text:
            errors.append(f"index.md: missing link to {name}")
        slug = name.removesuffix(".md")
        if f"({slug}/readme.md)" not in text:
            errors.append(f"index.md: missing link to {slug}/readme.md")

    for slug, filename in DEEP_GUIDE_PATHS:
        if f"({slug}/{filename})" not in text:
            errors.append(f"index.md: missing link to {slug}/{filename}")

    for op_name in sorted(OPERATIONAL_FILES - {"index.md"}):
        if f"({op_name})" not in text:
            errors.append(f"index.md: missing link to {op_name}")

    return errors


def validate_language_guidance(root: Path = ROOT) -> list[str]:
    """Run all language guidance and eval suite contract checks against ``root``.

    Args:
        root: Repository root containing ``docs/languages``.

    Returns:
        Aggregated list of error strings; empty when validation passes.

    Raises:
        None.

    Time complexity:
        O(N * M), dominated by scanning all Markdown files in ``docs/languages``.

    Space complexity:
        O(M + E), where M is the largest scanned file and E is error count.
    """
    lang_dir = root / "docs" / "languages"
    errors = check_presence(root, lang_dir)
    errors.extend(check_universal_guardrails(lang_dir))
    errors.extend(check_language_files(lang_dir))
    errors.extend(check_index_coverage(lang_dir))
    errors.extend(check_eval_suite(root))
    return errors


def main() -> int:
    """CLI entry point for validating language guidance and eval contracts.

    Args:
        None.

    Returns:
        Process exit code: ``0`` on PASS, ``1`` on FAIL.

    Raises:
        None.

    Time complexity:
        O(N * M) via ``validate_language_guidance``.

    Space complexity:
        O(M + E) via ``validate_language_guidance``.
    """
    errors = validate_language_guidance(ROOT)
    if errors:
        print("language guidance validation: FAIL")
        for error in errors:
            print(f"- {error}")
        return 1

    tasks_dir = ROOT / "evals" / "tasks"
    discovered_eval_count = (
        len([p for p in tasks_dir.iterdir() if p.is_dir()]) if tasks_dir.is_dir() else 0
    )
    eval_summary = (
        f"{discovered_eval_count}"
        if tasks_dir.is_dir()
        else "0 (lean install; evals/ omitted)"
    )

    print("language guidance validation: PASS")
    print(
        f"language files: {len(LANGUAGE_FILES)} "
        f"(tier-1: {len(TIER_1_FILES)}, tier-2: {len(TIER_2_FILES)})"
    )
    print(f"language readmes: {len(LANGUAGE_README_DIRS)}")
    print(f"operational files: {len(OPERATIONAL_FILES)}")
    print(f"eval tasks: {eval_summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
