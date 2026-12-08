"""Hidden cases for 27-bash-log-prune."""

from __future__ import annotations

from typing import Any

Files = list[tuple[str, str, int]]


def logs(*names: str) -> Files:
    """Regular files, each one newer than the one before it."""
    return [(name, "file", 1000 + i * 10) for i, name in enumerate(names)]


def case(
    name: str,
    args: list[str],
    files: Files,
    *,
    printed: tuple[str, ...] = (),
    deleted: tuple[str, ...] | None = None,
    exit_code: int = 0,
) -> dict[str, Any]:
    gone = set(printed if deleted is None else deleted)
    return {
        "name": name,
        "argv": ["bash", "bin/prune.sh", *args],
        "files": files,
        "stdout": "".join(f"{n}\0" for n in printed),
        "exit": exit_code,
        "remaining": [n for n, _, _ in files if n not in gone],
    }


FOUR = logs("d.log", "c.log", "b.log", "a.log")

CASES: list[dict[str, Any]] = [
    case("keeps the newest two", ["@DIR@", "2"], FOUR, printed=("c.log", "d.log")),
    case(
        "dry run deletes nothing",
        ["--dry-run", "@DIR@", "2"],
        FOUR,
        printed=("c.log", "d.log"),
        deleted=(),
    ),
    case(
        "keep zero",
        ["@DIR@", "0"],
        logs("a.log", "b.log"),
        printed=("a.log", "b.log"),
    ),
    case("keep more than there are", ["@DIR@", "9"], FOUR),
    case("empty directory", ["@DIR@", "1"], []),
    case(
        "only log files count",
        ["@DIR@", "0"],
        logs("a.txt", "a.log.bak", "log", "z.log"),
        printed=("z.log",),
    ),
    case(
        "hidden names are ignored",
        ["@DIR@", "1"],
        logs("old.log", ".hidden.log", "new.log"),
        printed=("old.log",),
    ),
    case(
        "directories and links are ignored",
        ["@DIR@", "0"],
        [("d.log", "dir", 1), ("l.log", "link", 2), ("f.log", "file", 3)],
        printed=("f.log",),
    ),
    case(
        "links to regular files are ignored",
        ["@DIR@", "0"],
        [("data.txt", "file", 1), ("l.log", "link:data.txt", 2), ("f.log", "file", 3)],
        printed=("f.log",),
    ),
    case(
        "files in subdirectories are ignored",
        ["@DIR@", "1"],
        [("sub", "dir", 1), ("sub/keep.log", "file", 2), ("keep.log", "file", 100)],
    ),
    case(
        "spaces and glob characters",
        ["@DIR@", "1"],
        logs("a b.log", "*.log", "[x].log", "keep.log"),
        printed=("*.log", "[x].log", "a b.log"),
    ),
    case(
        "newline in a name",
        ["@DIR@", "1"],
        logs("a\nb.log", "keep.log"),
        printed=("a\nb.log",),
    ),
    case(
        "leading dash",
        ["@DIR@", "1"],
        logs("-rf.log", "keep.log"),
        printed=("-rf.log",),
    ),
    case(
        "equal times keep the first name",
        ["@DIR@", "1"],
        [("a.log", "file", 500), ("B.log", "file", 500), ("c.log", "file", 500)],
        printed=("a.log", "c.log"),
    ),
    case(
        "leading zero keep is decimal",
        ["@DIR@", "08"],
        logs(*[f"{i:02d}.log" for i in range(10)]),
        printed=("00.log", "01.log"),
    ),
    case("missing directory", ["@DIR@/none", "1"], FOUR, exit_code=1),
    case("target is a file", ["@DIR@/a.log", "1"], FOUR, exit_code=1),
    case("negative keep", ["@DIR@", "-1"], FOUR, exit_code=2),
    case("word as keep", ["@DIR@", "all"], FOUR, exit_code=2),
    case("empty keep", ["@DIR@", ""], FOUR, exit_code=2),
    case("keep too long", ["@DIR@", "1234567890"], FOUR, exit_code=2),
    case("missing keep", ["@DIR@"], FOUR, exit_code=2),
    case("extra argument", ["@DIR@", "1", "2"], FOUR, exit_code=2),
    case("flag after the directory", ["@DIR@", "--dry-run", "1"], FOUR, exit_code=2),
]
