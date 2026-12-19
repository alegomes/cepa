"""What kind of FAILURE a build was: a failing test or a compile/collection error.

One home for the rule, shared by capture-build-result (which classifies over the
WHOLE build output and records `failure_kind` + `failing_tests` in
last-build.json) and gate-advance (which trusts that field and falls back to the
recorded `tail` for a state written before the field existed).

Why the whole output and not the tail: Maven with `-am` ends with its help block
(`[Help 1]`, `-rf :module`), 13 lines that push the surefire summary and the
`Failed to execute goal ...` line out of a 12-line tail. The gate then saw no test
marker, refused the test-first red commit and called the failure a compilation
error (fb-20261205-7, fb-20261207-1, fb-20261218-1).
"""

import re

COMPILE_MARKERS = [re.compile(p, re.M) for p in (
    # maven
    r"COMPILATION ERROR", r"Compilation failure", r"maven-compiler-plugin",
    r"cannot find symbol",
    # pytest collection
    r"errors? during collection", r"ImportError", r"ModuleNotFoundError",
    r"SyntaxError", r"IndentationError",
    # js
    r"Failed to compile", r"Cannot find module", r"\bTS\d{4}\b",
    # go
    r"\[build failed\]", r"undefined:", r"cannot use", r"syntax error",
    # cargo
    r"error\[E\d+\]", r"could not compile",
)]
TEST_MARKERS = [re.compile(p, re.M) for p in (
    # maven
    r"Tests run: \d+, Failures: [1-9]", r"Tests run: \d+, Failures: \d+, Errors: [1-9]",
    r"There (?:are|were) test failures", r"<<< FAILURE!", r"<<< ERROR!",
    r"maven-surefire-plugin", r"maven-failsafe-plugin",
    # pytest
    r"\b\d+ failed\b",
    # jest / vitest
    r"Tests:?\s+.*\b\d+ failed", r"✕", r"^FAIL ",
    # go (also covers the repo's script-style `FAIL  name`)
    r"--- FAIL:", r"^FAIL\s",
    # cargo
    r"test result: FAILED", r"panicked at",
)]

# Maven names the plugin that stopped the build. It is the decisive line: an
# assertion message in the test output may contain "undefined:" or "syntax error",
# the goal line never lies about which plugin failed.
_MVN_FAILED_GOAL = re.compile(
    r"Failed to execute goal \S*?(maven-compiler-plugin|maven-surefire-plugin|maven-failsafe-plugin)")

_MVN_FAILED_CLASS = re.compile(r"<<< (?:FAILURE|ERROR)! -+ in ([\w.$]+)")
_MVN_RESULTS_LINE = re.compile(r"^\[ERROR\]\s+([A-Z][\w$]*)\.\w+:\d+", re.M)
_PYTEST_FAILED = re.compile(r"^(?:FAILED|ERROR) ([^\s:]+)::", re.M)

MAX_FAILING_TESTS = 10


def _tail(text: str, lines: int = 12) -> str:
    return "\n".join(text.splitlines()[-lines:])


def classify(text: str, window: str = None):
    """'test' | 'compile' | None for a FAILURE build output.

    `text` is the whole output; Maven is decided by the plugin of its
    `Failed to execute goal` line wherever it is. Any other tool is judged by
    the markers in `window` (default: the last 12 lines of `text`), compile
    first: fail-closed, a doubt never becomes "test".
    """
    text = text or ""
    goals = {m.group(1) for m in _MVN_FAILED_GOAL.finditer(text)}
    if "maven-compiler-plugin" in goals:
        return "compile"
    if goals:
        return "test"
    window = _tail(text) if window is None else window
    if not window.strip():
        return None
    if any(m.search(window) for m in COMPILE_MARKERS):
        return "compile"
    if any(m.search(window) for m in TEST_MARKERS):
        return "test"
    return None


def failing_tests(text: str):
    """Simple names of the failing test classes (Maven) or files (pytest), in order."""
    names = []
    for m in _MVN_FAILED_CLASS.finditer(text or ""):
        names.append(m.group(1).rsplit(".", 1)[-1])
    for m in _MVN_RESULTS_LINE.finditer(text or ""):
        names.append(m.group(1))
    for m in _PYTEST_FAILED.finditer(text or ""):
        names.append(m.group(1))
    seen, out = set(), []
    for n in names:
        if n not in seen and n not in ("Tests", "Failures", "Errors"):
            seen.add(n)
            out.append(n)
    return out[:MAX_FAILING_TESTS]
