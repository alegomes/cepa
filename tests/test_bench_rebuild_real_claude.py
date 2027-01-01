#!/usr/bin/env python3
# real-claude check
"""`tests/eval/bench rebuild` with the REAL `claude` (CS-3 of
docs/spec/bancada-de-medicao.md): the two shipped configurations build the same
trivial item, at the same time, each over its own toy repo with a committed
CLAUDE.md. Each build must be valid, load the declared plugins and no others,
read no instruction file but the repo's CLAUDE.md, and leave the change on its
`bench/<id>` branch with the toy repo otherwise as it was.

What the fake builder can show is in `tests/test_bench_rebuild.py`.

It is NOT part of the suite (marker line above). Run it after changing
`tests/eval/bench` or `tests/eval/configs`:

    tests/run-all.sh --real-claude bench_rebuild

    python3 tests/test_bench_rebuild_real_claude.py
    python3 tests/test_bench_rebuild_real_claude.py --keep   # keeps the tmp
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BENCH = REPO / "tests" / "eval" / "bench"
# Under 600 s: whoever runs this file has a 10-minute cap per command. The two
# builds run at the same time, so this is also the cap of the file.
SESSION_LIMIT_SEC = int(os.environ.get("CEPA_REAL_CLAUDE_TIMEOUT", "480"))
CONFIGS = {"no-cepa": [], "build-solo": ["build-solo", "common"]}

ITEM_TEXT = """\
Add a greeting.
AC1: greet.py defines greet(name), which returns "hello, " followed by the name.
AC2: test_greet.py tests it with `unittest`.
Run the tests from the repo root with `python3 -m unittest`.
"""

FAILURES = []


def check(name, ok, detail=""):
    print(f"  ok  {name}" if ok else f"FAIL {name}")
    if not ok:
        FAILURES.append(name)
        if detail:
            print(f"       {detail}")


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
                          cwd=str(cwd), capture_output=True, text=True,
                          check=True).stdout.strip()


def state(root):
    return (git(root, "rev-parse", "HEAD"), git(root, "symbolic-ref", "HEAD"),
            git(root, "status", "--porcelain", "--untracked-files=all"))


def build_fixture(root, home, run):
    root.mkdir(parents=True)
    (root / "CLAUDE.md").write_text("A toy repo. Keep the code short.\n")
    (root / ".gitignore").write_text("__pycache__/\n")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "start")
    data = json.dumps({"run": run, "items": [
        {"id": "GREET", "repo": str(root), "base_commit": git(root, "rev-parse", "HEAD"),
         "item_text": ITEM_TEXT, "spec": "", "red_test": ""}]}).encode()
    (home / run).mkdir(parents=True)
    (home / run / "list.json").write_bytes(data)
    (home / run / "list.sha256").write_text(hashlib.sha256(data).hexdigest())
    return state(root)


def rebuild(run, config, env, results):
    cmd = [sys.executable, str(BENCH), "rebuild", "GREET", "--run", run,
           "--config", config, "--timeout", str(SESSION_LIMIT_SEC)]
    try:
        # The bench ends the session itself; the margin is for its cleanup.
        p = subprocess.run(cmd, capture_output=True, text=True, env=env,
                           stdin=subprocess.DEVNULL, timeout=SESSION_LIMIT_SEC + 60)
        results[config] = (p.returncode, p.stdout + p.stderr)
    except subprocess.TimeoutExpired:
        results[config] = (None, "the bench itself did not return")


def test_bench_rebuild_with_the_real_claude():
    if os.environ.get("CEPA_SKIP_REAL_CLAUDE") == "1":
        print("  ok  CS-3 pulado de propósito (CEPA_SKIP_REAL_CLAUDE=1)")
        return
    if not shutil.which("claude"):
        print("  ok  CS-3 pulado: sem `claude` no PATH")
        return
    keep = "--keep" in sys.argv
    # Under /tmp, not $TMPDIR: the logs of a red run have to survive.
    tmp = Path(tempfile.mkdtemp(prefix="cs3-bench-rebuild-", dir="/tmp"))
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("CEPA_") or k.startswith("CEPA_REAL_CLAUDE_")}
    env["CEPA_BENCH_HOME"] = str(tmp / "home")
    env["CEPA_TELEMETRY_DIR"] = str(tmp / "telemetry")
    try:
        cases, results, threads = {}, {}, []
        for config in CONFIGS:
            root = tmp / config / "shop"
            cases[config] = (root, build_fixture(root, tmp / "home", config))
            threads.append(threading.Thread(
                target=rebuild, args=(config, config, env, results)))
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        for config, (root, before) in cases.items():
            label = f"CS-3 [{config}]"
            rc, out = results.get(config, (None, "the thread died"))
            builds = tmp / "home" / config / "builds"
            paths = list(builds.glob("*.json"))
            record = json.loads(paths[0].read_text()) if len(paths) == 1 else {}
            where = f"dir {builds}"
            check(f"{label}: bench rebuild exits 0", rc == 0,
                  f"rc={rc}; {out}; {where}")
            check(f"{label}: the build is valid", record.get("valid") is True,
                  f"{record.get('invalid_reasons')}; {where}")
            loaded = sorted(p["name"] for p in record.get("plugins", []))
            check(f"{label}: the declared plugins and no others",
                  loaded == CONFIGS[config], f"{loaded}; {where}")
            hooks = record.get("hooks_loaded", [])
            registered = record.get("hooks_registered")
            check(f"{label}: the hooks",
                  registered == len(hooks) == 0 if config == "no-cepa"
                  else bool(hooks) and bool(registered), f"{registered} {hooks}")
            seen = [os.path.realpath(p) for p in record.get("instructions", [])]
            want = [os.path.join(os.path.realpath(record.get("tree", "/none")),
                                 "CLAUDE.md")]
            check(f"{label}: only the repo's CLAUDE.md was loaded", seen == want,
                  f"{seen} != {want}; {where}")
            branch = record.get("branch", "")
            show = subprocess.run(["git", "show", f"{branch}:greet.py"], cwd=root,
                                  capture_output=True, text=True)
            check(f"{label}: the branch holds the change",
                  "def greet(" in show.stdout, show.stdout + show.stderr)
            check(f"{label}: tokens were counted",
                  (record.get("weighted_tokens") or 0) > 0, where)
            check(f"{label}: main tree clean and HEAD unchanged",
                  state(root) == before and before[2] == "", f"{before}\n{state(root)}")
            check(f"{label}: the tree is removed",
                  bool(record.get("tree")) and not os.path.lexists(record["tree"]),
                  f"{record.get('tree')}")
    finally:
        if keep or FAILURES:
            print(f"  (mantido: {tmp})")
        else:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    test_bench_rebuild_with_the_real_claude()
    print(f"\n{len(FAILURES)} failure(s)" if FAILURES else "\nall green")
    sys.exit(1 if FAILURES else 0)
