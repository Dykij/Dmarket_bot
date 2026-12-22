"""Small mutation test: plant one change at a time in a money module and check that tests fail.

A mutant that every test still passes on is "survived": the tests do not pin that behaviour.
The repository is copied to a temp directory first; the working tree is never modified.

Usage: python -I -B scripts/mutation_check.py src/utils/units.py tests/unit/test_units.py ...
(the first argument list is the source file; everything after it is a pytest target)
"""

from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# (pattern, replacement) pairs; every match is one mutant.
OPERATOR_MUTANTS: list[tuple[str, str]] = [
    (r"(?<![<>=!])<(?!=)", "<="),
    (r"<=", "<"),
    (r"(?<![<>=!])>(?!=)", ">="),
    (r">=", ">"),
    (r"\+(?!=)", "-"),
    (r"(?<!\*)\*(?![*=])", "/"),
    (r"\bround\(", "int("),
    (r"\bTrue\b", "False"),
    (r"\bis None\b", "is not None"),
    (r"\b0\.0\b", "1.0"),
    (r"\b100\.0\b", "10.0"),
    (r"\b100\b", "101"),
]


def _docstring_lines(source: str) -> set[int]:
    """Line numbers covered by docstrings: mutating prose is not a mutant."""
    lines: set[int] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            doc = node.body[0] if node.body else None
            if isinstance(doc, ast.Expr) and isinstance(doc.value, ast.Constant) and isinstance(doc.value.value, str):
                lines.update(range(doc.lineno, (doc.end_lineno or doc.lineno) + 1))
    return lines


def _mutants(source: str) -> list[tuple[int, str, str]]:
    """Return (line_no, original_line, mutated_line) for each single-site mutant in code."""
    out: list[tuple[int, str, str]] = []
    skip = _docstring_lines(source)
    for no, line in enumerate(source.splitlines(), 1):
        stripped = line.strip()
        if no in skip or stripped.startswith("#") or not stripped:
            continue
        for pattern, repl in OPERATOR_MUTANTS:
            for m in re.finditer(pattern, line):
                mutated = line[: m.start()] + repl + line[m.end() :]
                if mutated != line:
                    out.append((no, line, mutated))
    return out


def _run_tests(workdir: Path, targets: list[str]) -> bool:
    """True when the tests pass."""
    env = dict(os.environ, DRY_RUN="true", DMARKET_DATA_DIR=str(workdir / "data"))
    (workdir / "data").mkdir(exist_ok=True)
    proc = subprocess.run(
        [sys.executable, "-I", "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", *targets],
        cwd=workdir,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )
    return proc.returncode == 0


def main(argv: list[str]) -> int:
    source_rel, targets = argv[0], argv[1:]
    source_path = REPO / source_rel
    original = source_path.read_text(encoding="utf-8")
    lines = original.splitlines(keepends=True)

    with tempfile.TemporaryDirectory(prefix="mutcheck_") as tmp:
        work = Path(tmp) / "repo"
        shutil.copytree(REPO / "src", work / "src", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(REPO / "tests", work / "tests", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(REPO / "pytest.ini", work / "pytest.ini")
        target_in_work = work / source_rel

        assert _run_tests(work, targets), "baseline tests must pass before mutating"
        mutants = _mutants(original)
        killed = survived = 0
        survivors: list[str] = []
        for no, orig_line, mut_line in mutants:
            new_lines = list(lines)
            ending = "\n" if lines[no - 1].endswith("\n") else ""
            new_lines[no - 1] = mut_line.rstrip("\n") + ending
            target_in_work.write_text("".join(new_lines), encoding="utf-8")
            if _run_tests(work, targets):
                survived += 1
                survivors.append(f"{source_rel}:{no}: {orig_line.strip()}  ->  {mut_line.strip()}")
            else:
                killed += 1
        target_in_work.write_text(original, encoding="utf-8")

    total = killed + survived
    print(f"mutants: {total}  killed: {killed}  survived: {survived}  score: {killed / max(total, 1):.1%}")
    for s in survivors:
        print("SURVIVED", s)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
