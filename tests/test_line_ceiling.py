#!/usr/bin/env python3
# repo-wide check
"""`cepa run` plus `cepa queue` stay under a line ceiling.

No third-party dependency — run with `tests/run-all.sh --quick test_line_ceiling`.
Exits non-zero when any check fails.

The growth lock of docs/next-major-version.md section 5.3, change 5: "Fixes only"
failed twice as an instruction, so it is a test. The total of the two files must
equal START plus the deltas in CHANGES:

- over it: something new entered and nothing of the same size left;
- under it: the ceiling falls with the total, or the freed lines become room to grow.

Only an item that was already open on 2026-12-29 may raise the ceiling, once, by
the size it adds. Any item may lower it, as often as it removes lines.
"""

import contextlib
import io
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FILES = ("common/bin/cepa-run", "common/bin/cepa-queue")
START = 23967  # `wc -l` on 2026-12-30: 13123 + 10844

# Ordered ledger: ("<queue>/<item>", +lines or -lines). Append, do not rewrite.
CHANGES = [
    ("proxima-versao-fase-1/v-next-delete-maestro", -274),
]

# The closed list of items that may raise. No new item gets in.
# The document counts 32: mechanical-mutation-before-the-agent/CS-13 is left out
# because it closed (commit 421cc517) before START was measured.
# Three were re-queued in proxima-versao-fase-1 under a new name. They use the
# single raise of the ORIGINAL name, written here:
#   apagar-maestro              -> v-next-delete-maestro
#   hook-guarda-arquivo-recusado -> v-next-keep-refused-proof
#   bancada-de-medicao          -> bench-1..bench-12 (one raise shared)
OPEN_ON_2026_12_29 = frozenset(
    f"{queue}/{item}" for queue, items in {
        "cepa-espiral-c2": "C2-1 C2-2",
        "cepa": "maestro-calibrar-porteiro teste-grava-marcador-na-home-real "
                "teste-cabecalho-do-run-na-bateria testes-que-oscilam-com-carga "
                "fix-diz-que-build-solo-nao-tem-fluxo-de-bug "
                "doctor-avisa-caminho-antigo-no-claude-md apagar-maestro readme-51-recusas "
                "hook-guarda-arquivo-recusado bancada-de-medicao perguntas-do-cepa-run "
                "run-totals-wrong-in-rare-cases",
        "destructive-shell-guard": "CS-1 CS-2 CS-3 CS-4 CS-5 CS-6 CS-7 CS-8 CS-9 register-hook",
        "mechanical-mutation-before-the-agent": "CS-14 CS-15",
        "proof-proportional-to-risk": "resumed-item-keeps-first-starting-commit "
                                      "quoted-verdict-in-malformed-proof-file "
                                      "proof-request-says-how-to-find-earlier-commits "
                                      "test-pins-ignored-queue-files "
                                      "proven-with-trailing-text-skips-the-checks",
    }.items() for item in items.split())

# Open on 2026-12-29 too, but the queue is held until `cepa run` is split.
HELD = frozenset(f"test-selection-by-impact/CS-{n}" for n in range(1, 13))

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def count_lines(root):
    """{file: newline count, as `wc -l`}; None for a file that is not there."""
    return {name: (root / name).read_bytes().count(b"\n") if (root / name).is_file() else None
            for name in FILES}


def problems(counts, changes):
    """Every reason the ledger or the two files break the lock. Empty = fine."""
    found, raised = [], set()
    for item, delta in changes:
        if delta == 0:
            found.append(f"{item}: a delta of 0 changes nothing; delete the line")
        elif delta > 0:
            if item in HELD:
                found.append(f"{item} may not raise the ceiling: its queue is held until "
                             "`cepa run` is split")
            elif item not in OPEN_ON_2026_12_29:
                found.append(f"{item} may not raise the ceiling: it was not open on 2026-12-29")
            elif item in raised:
                found.append(f"{item} raised the ceiling twice; an item raises it once")
            raised.add(item)

    missing = [name for name, count in counts.items() if count is None]
    if missing:
        return found + [f"missing file {name}: if it was renamed, update FILES" for name in missing]

    total = sum(counts.values())
    ceiling = START + sum(delta for _, delta in changes)
    each = ", ".join(f"{name} {count}" for name, count in counts.items())
    if total > ceiling:
        found.append(
            f"total {total} is over the ceiling {ceiling} by {total - ceiling} ({each}). "
            f"Remove {total - ceiling} line(s) in the same change, or, for an item in "
            f"OPEN_ON_2026_12_29 that has not raised yet, add to CHANGES: "
            f'("<queue>/<item>", {total - ceiling}),')
    elif total < ceiling:
        found.append(
            f"total {total} is under the ceiling {ceiling} ({each}). The ceiling falls "
            f'with it: add to CHANGES: ("<queue>/<item>", -{ceiling - total}),')
    return found


def real_check(root, changes):
    """Print the verdict on the tree at `root`; True when it is fine. Leaves FAILURES alone."""
    got = problems(count_lines(root), changes)
    for problem in got:
        print(f"FAIL  line ceiling  {problem}")
    name = "`cepa run` plus `cepa queue` are at the line ceiling"
    print(f"FAIL  {name}  {len(got)} problem(s)" if got else f"  ok  {name}")
    return not got


# --- each rule goes red on its own defect ----------------------------------

def run_main(total, changes):
    """main() on a temp tree of `total` lines, output captured:
    (exit code, its problem lines, its summary lines)."""
    real = {key: globals()[key] for key in ("REPO", "CHANGES", "FAILURES", "self_test")}
    out, code = io.StringIO(), 0
    with tempfile.TemporaryDirectory() as tmp:
        for name, count in zip(FILES, (total - 100, 100)):
            (Path(tmp) / name).parent.mkdir(parents=True, exist_ok=True)
            (Path(tmp) / name).write_text("\n" * count, encoding="utf-8")
        globals().update(REPO=Path(tmp), CHANGES=changes, FAILURES=[], self_test=lambda: None)
        try:
            with contextlib.redirect_stdout(out):
                main()
        except SystemExit as stop:
            code = stop.code
        finally:
            globals().update(real)
    lines = out.getvalue().splitlines()
    return (code, [line for line in lines if line.startswith("FAIL  line ceiling")],
            [line for line in lines if "are at the line ceiling" in line])

def self_test():
    def counts(total):
        return {FILES[0]: total - 100, FILES[1]: 100}

    def one(name, total, changes, *expected):
        got = problems(counts(total), changes)
        check(f"self-test: {name}",
              len(got) == 1 and all(text in got[0] for text in expected), got)

    def green(name, total, changes):
        got = problems(counts(total), changes)
        check(f"self-test: {name}", not got, got)

    listed, other = "cepa/readme-51-recusas", "cepa/apagar-maestro"

    check("self-test: the lists have 31 and 12 items and do not overlap",
          (len(OPEN_ON_2026_12_29), len(HELD), len(OPEN_ON_2026_12_29 & HELD)) == (31, 12, 0),
          (len(OPEN_ON_2026_12_29), len(HELD)))
    green("exactly at the ceiling", START, [])
    one("one line over", START + 1, [], f"total {START + 1}", f"ceiling {START} by 1",
        f"{FILES[0]} {START - 99}", f"{FILES[1]} 100", "Remove 1 line(s)", '("<queue>/<item>", 1),')
    one("one line under", START - 1, [], f"under the ceiling {START}",
        f"{FILES[1]} 100", '("<queue>/<item>", -1),')

    green("a listed item raises", START + 5, [(listed, 5)])
    green("two listed items raise", START + 7, [(listed, 5), (other, 2)])
    one("a raise does not give one line more", START + 6, [(listed, 5)], f"ceiling {START + 5} by 1")
    green("any item lowers, more than once", START - 3, [("q/new", -1), ("q/new", -2)])
    green("an item lowers and raises once", START + 2, [(listed, -1), (listed, 3)])
    one("a lowered ceiling holds", START, [("q/new", -4)], f"ceiling {START - 4} by 4")

    one("unlisted item", START + 5, [("q/new", 5)], "q/new", "was not open on 2026-12-29")
    one("closed CS-13", START + 5, [("mechanical-mutation-before-the-agent/CS-13", 5)],
        "was not open")
    one("held item", START + 5, [("test-selection-by-impact/CS-12", 5)], "is held")
    one("second raise", START + 5, [(listed, 2), (listed, 3)], listed, "twice")
    one("zero delta", START, [(listed, 0)], listed, "delta of 0")

    got = problems({FILES[0]: None, FILES[1]: 100}, [])
    check("self-test: a missing file is named, not counted as 0",
          len(got) == 1 and f"missing file {FILES[0]}" in got[0], got)
    got = problems({FILES[0]: None, FILES[1]: 100}, [("q/new", 5)])
    check("self-test: a missing file does not hide a ledger problem",
          len(got) == 2 and "q/new" in got[0] and f"missing file {FILES[0]}" in got[1], got)

    def several(name, got, *expected):
        check(f"self-test: {name}",
              len(got) == len(expected) and all(text in line for text, line in zip(expected, got)),
              got)

    zero = f"{listed}: a delta of 0"
    several("every problem of one run is kept, in order",
            problems({FILES[0]: None, FILES[1]: None},
                     [(listed, 0), ("q/new", 5), ("test-selection-by-impact/CS-1", 5),
                      (listed, 2), (listed, 3), (listed, 0)]),
            zero, "q/new may not raise the ceiling: it was not open",
            "test-selection-by-impact/CS-1 may not raise the ceiling: its queue is held",
            f"{listed} raised the ceiling twice", zero,
            f"missing file {FILES[0]}", f"missing file {FILES[1]}")
    several("over the ceiling does not hide a ledger problem",
            problems(counts(START + 9), [("q/new", 5)]),
            "q/new may not raise", f"over the ceiling {START + 5} by 4")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, text in zip(FILES, ("a\nb\nc\n", "d\n\nno newline at the end")):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text, encoding="utf-8")
        got = count_lines(root)
        check("self-test: files on disk are counted as `wc -l`",
              got == {FILES[0]: 3, FILES[1]: 2}, got)
        (root / FILES[1]).unlink()
        got = count_lines(root)
        check("self-test: a file gone from disk is None",
              got == {FILES[0]: 3, FILES[1]: None}, got)

    code, lines, _ = run_main(START + 1, [])
    check("self-test: main() exits 1 and its FAIL line has the total, the ceiling and the way out",
          code == 1 and len(lines) == 1 and all(
              text in lines[0] for text in
              (f"total {START + 1}", f"ceiling {START} by 1", "Remove 1 line(s)")),
          (code, lines))
    code, lines, summary = run_main(START, [("q/new", 5)])
    check("self-test: main() prints one FAIL line per problem",
          code == 1 and len(lines) == 2 and "q/new" in lines[0] and "under the ceiling" in lines[1],
          (code, lines))
    check("self-test: main() sums up the problems with their number",
          len(summary) == 1 and summary[0].startswith("FAIL  ") and "2 problem(s)" in summary[0],
          summary)
    code, lines, summary = run_main(START - 4, [("q/new", -4)])
    check("self-test: main() passes at the ceiling its ledger sets, with no FAIL line",
          (code, lines) == (0, []), (code, lines))
    check("self-test: main() sums up a fine tree with an ok line",
          len(summary) == 1 and summary[0].startswith("  ok  "), summary)
    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
        fine = real_check(Path(tmp), [])
    check("self-test: real_check reads the tree it is given, not REPO", not fine)


# --- the real repo ---------------------------------------------------------

def main():
    self_test()

    if not real_check(REPO, CHANGES):
        FAILURES.append("line ceiling")

    if FAILURES:
        print(f"\n{len(FAILURES)} failure(s)")
        sys.exit(1)
    print("\nall ok")


if __name__ == "__main__":
    main()
