#!/usr/bin/env python3
# repo-wide check
"""The maestro plugin was removed on 2026-12-30 and nothing live points at it.

No third-party dependency. Run with `tests/run-all.sh --quick test_maestro_removed`.
Exits non-zero when any check fails.

The way back is the tag `before-maestro-removal`. History (BACKLOG.md, .claude/,
docs/proof, docs/archive, docs/reviews, docs/spec, docs/epics, docs/estrategia-*)
keeps what it said and is not read here; the word "maestro" alone is allowed.
What is refused is a pointer a reader could follow: a `/maestro:` command or a
path inside the removed folder.
"""

import importlib.machinery
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

# The session-log hook is loaded below (see tests/_isolated_telemetry.py).
from _isolated_telemetry import isolate
isolate()

REPO = Path(__file__).resolve().parent.parent
QUEUE = REPO / "common" / "bin" / "cepa-queue"

# A command or a file of the removed plugin.
POINTER = re.compile(r"/maestro:|maestro:(program-plan|run|resume)|maestro/(bin|commands|_vendor|\.claude-plugin|plan-template|spike)"
                     r"|maestro-(programs|gatekeeper|wave-state|prune|poll|fork-settings)")
PLUGIN_DIRS = ("board-flow", "build-hex", "build-solo", "build-team", "common", "compass",
               "design", "discovery", "docs-topology", "marketing", "review-gate")
# Dated records that happen to sit in docs/.
HISTORY_DIRS = ("docs/proof/", "docs/archive/", "docs/reviews/", "docs/spec/", "docs/epics/")
HISTORY_FILES = ("docs/next-major-version.md", "docs/strategy-is-cepa-worth-it.md",
                 "docs/features/maestro.md")

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def live_files():
    out = subprocess.run(["git", "ls-files", "-z"], cwd=REPO, capture_output=True,
                         text=True, check=True).stdout
    for rel in out.split("\0"):
        top = rel.split("/", 1)[0]
        if not (rel in ("README.md", "agents-overview.md", ".claude-plugin/marketplace.json")
                or top in PLUGIN_DIRS or top in ("bin", "docs")):
            continue
        if rel.startswith(HISTORY_DIRS) or rel.startswith("docs/estrategia-") or rel in HISTORY_FILES:
            continue
        if "/_vendor/" in rel or not (REPO / rel).is_file():
            continue
        yield rel


def waves_plan_refusals():
    """Old waves plans are still on disk in client repos: every queue subcommand
    keeps refusing them, with its exit code, and says nothing runs them."""
    text = "schema_version: 2\nmode: parallel-waves\nprogram: w\nwaves: []\n"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        subprocess.run(["git", "-C", tmp, "init", "-q"], check=True)
        plan = root / ".claude" / "programs" / "w" / "plan.yaml"
        plan.parent.mkdir(parents=True)
        plan.write_text(text, encoding="utf-8")
        items = root / "items.json"
        items.write_text('[{"id": "A", "title": "t", "why": "w", "human_pending": null}]', encoding="utf-8")
        board = root / "board.json"
        board.write_text("[]", encoding="utf-8")

        def run(*args):
            return subprocess.run([sys.executable, str(QUEUE), *args, "--repo", tmp],
                                  cwd=tmp, capture_output=True, text=True)

        for args, code in ((("batch", "w"), 3), (("status", "w"), 3), (("show", "w"), 3),
                           (("reconcile", "w", "--board", str(board)), 3),
                           (("check-name", "w"), 3),
                           (("write", "w", "--items", str(items), "--source", "t"), 3),
                           (("migrate", "w"), 3)):
            r = run(*args)
            said = r.stdout + r.stderr
            check(f"waves plan, `cepa queue {args[0]}`: exit {code}, says it was removed",
                  r.returncode == code and "plugin maestro, removido" in said
                  and "before-maestro-removal" in said and not POINTER.search(said),
                  f"rc={r.returncode} {said[:300]}")
        r = subprocess.run([sys.executable, str(QUEUE), "validate", str(plan)],
                           cwd=tmp, capture_output=True, text=True)
        check("waves plan, `cepa queue validate`: exit 2, says it was removed",
              r.returncode == 2 and "before-maestro-removal" in r.stderr, r.stderr[:300])
        subprocess.run(["git", "-C", tmp, "-c", "user.email=t@t", "-c", "user.name=t",
                        "commit", "-q", "--allow-empty", "-m", "base"], check=True)
        wave = root / "wave.yaml"
        wave.write_text(text.replace("waves: []", "waves: [{id: 1, slices: []}]"),
                        encoding="utf-8")
        dor = subprocess.run([sys.executable, str(REPO / "common" / "bin" / "cepa-dor"),
                              str(wave), "--repo", tmp], cwd=tmp, capture_output=True, text=True)
        check("`cepa dor` still reads a waves plan, its floor message names no plugin",
              "overhead das ondas" in dor.stdout and "maestro" not in dor.stdout,
              f"rc={dor.returncode} {dor.stdout[:400]}")
        check("the refusals left the waves plan as it was",
              plan.read_text(encoding="utf-8") == text)

        other = root / "other.yaml"
        other.write_text("schema_version: 2\nmode: nonsense\nprogram: o\n", encoding="utf-8")
        r = subprocess.run([sys.executable, str(QUEUE), "validate", str(other)],
                           cwd=tmp, capture_output=True, text=True)
        check("an unknown mode is not called a plan of the removed plugin",
              r.returncode == 2 and "nonsense" in r.stderr and "maestro" not in r.stderr,
              r.stderr[:300])


def main():
    check("the maestro/ folder is gone", not (REPO / "maestro").exists())

    market = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    names = [p["name"] for p in market["plugins"]]
    check("marketplace.json does not list maestro", "maestro" not in names, names)

    loader = importlib.machinery.SourceFileLoader("gen_vendor", str(REPO / "bin" / "gen-vendor.py"))
    gen = importlib.util.module_from_spec(importlib.util.spec_from_loader("gen_vendor", loader))
    sys.dont_write_bytecode = True
    loader.exec_module(gen)
    check("gen-vendor copies nothing into maestro",
          not [c for c in gen.COPIES if c.startswith("maestro/")], gen.COPIES)

    loader = importlib.machinery.SourceFileLoader("features_index",
                                                  str(REPO / "bin" / "features-index.py"))
    index = importlib.util.module_from_spec(
        importlib.util.spec_from_loader("features_index", loader))
    loader.exec_module(index)
    sheet = REPO / "docs" / "features" / "maestro.md"
    head, body = index.load(sheet)
    check("the maestro sheet says `removed` and its note names the tag",
          head["state"] == "removed"
          and "before-maestro-removal" in head["next_version_note"], head)
    check("the pieces of a removed feature are not looked for in the tree",
          index.problems(sheet, head, body) == [], index.problems(sheet, head, body))
    missing = index.problems(sheet, dict(head, state="frozen"), body)
    check("the pieces of any other state still are",
          "piece `maestro/commands/run.md` does not exist" in missing, missing)

    files = list(live_files())
    check("the live files were found", len(files) > 100, len(files))
    hits = []
    for rel in files:
        text = (REPO / rel).read_text(encoding="utf-8", errors="replace")
        hits += [f"{rel}:{n}: {line.strip()[:100]}"
                 for n, line in enumerate(text.splitlines(), 1) if POINTER.search(line)]
    check("no live command, bin, hook or doc points into the removed plugin",
          not hits, f"{len(hits)} hit(s):\n    " + "\n    ".join(hits[:60]))

    r = subprocess.run([sys.executable, str(QUEUE), "promote", "any"], cwd=REPO,
                       capture_output=True, text=True)
    check("`cepa queue promote` is refused as an unknown subcommand",
          r.returncode == 2 and "'promote' is not a subcommand" in r.stderr,
          f"rc={r.returncode} {r.stderr[:200]}")

    waves_plan_refusals()

    log = importlib.machinery.SourceFileLoader(
        "session_log", str(REPO / "common" / "hooks" / "session-log.py"))
    session_log = importlib.util.module_from_spec(
        importlib.util.spec_from_loader("session_log", log))
    sys.path.insert(0, str(REPO / "common" / "hooks"))
    log.exec_module(session_log)
    check("the session log has no routine of the removed plugin",
          not [c for c in session_log.ROUTINES if c.startswith("maestro:")],
          session_log.ROUTINES)

    if FAILURES:
        print(f"\n{len(FAILURES)} failure(s): {', '.join(FAILURES)}")
        sys.exit(1)
    print("\nall green")


if __name__ == "__main__":
    main()
