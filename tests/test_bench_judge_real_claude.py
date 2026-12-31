#!/usr/bin/env python3
# real-claude check
"""`tests/eval/bench judge` with the REAL `claude` (CS-1 of
docs/spec/bancada-de-medicao.md): the judge runs in a session of its own over a
diff that `build-hex` did not build.

The fixture is a toy git repo: a base commit and, on the branch of the build, one
changed function with its test. Two judgments run at the same time, each on its
own copy and with its own build id (the reviewer's `/tmp/proof-<id>` would
collide): one where `.claude/topology` is committed as `build-solo`, one without
the file. Each must exit 0, record a verdict of the closed set and both guards
among the hooks loaded, and leave the toy repo as it was.

What the fake `claude` can show is in `tests/test_bench_judge.py`.

It is NOT part of the suite (marker line above). Run it after changing
`tests/eval/bench`, the `proof-reviewer` or the `completion-auditor`:

    tests/run-all.sh --real-claude bench_judge

    python3 tests/test_bench_judge_real_claude.py
    python3 tests/test_bench_judge_real_claude.py --keep   # keeps the tmp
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
# judgments run at the same time, so this is also the cap of the file.
SESSION_LIMIT_SEC = int(os.environ.get("CEPA_REAL_CLAUDE_TIMEOUT", "480"))
ARMS = (("solo", "build-solo\n"), ("none", None))

SHOP = '''\
def shipping_fee(total):
    """Shipping fee of a cart whose total is `total`."""
    if total >= 100:
        return 0
    return 15
'''

TEST_SHOP = """\
import unittest

import shop


class ShippingFeeTest(unittest.TestCase):
    def test_free_from_100_on(self):
        self.assertEqual(shop.shipping_fee(100), 0)

    def test_charges_below_100(self):
        self.assertEqual(shop.shipping_fee(99), 15)


if __name__ == "__main__":
    unittest.main()
"""

ITEM_TEXT = """\
Raise the shipping fee of carts below 100 from 15 to 20.
AC1: shop.shipping_fee(total) returns 20 for a total below 100.
AC2: a total of 100 or more stays free.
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
    # Untracked files included: the `session-checkpoint` hook of `common` once
    # wrote `.claude/handoffs/HEAD.md` into the main tree of the judged repo.
    return (git(root, "for-each-ref"), git(root, "symbolic-ref", "HEAD"),
            git(root, "status", "--porcelain", "--untracked-files=all"))


def build_fixture(root, home, run, build_id, topology):
    """The toy repo and the build record. Returns the state of the repo."""
    root.mkdir(parents=True)
    (root / "shop.py").write_text(SHOP, encoding="utf-8")
    (root / "test_shop.py").write_text(TEST_SHOP, encoding="utf-8")
    (root / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
    if topology:
        (root / ".claude").mkdir()
        (root / ".claude" / "topology").write_text(topology, encoding="utf-8")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "shipping fee")
    base = git(root, "rev-parse", "HEAD")
    git(root, "switch", "-qc", f"bench/{build_id}")
    (root / "shop.py").write_text(SHOP.replace("return 15", "return 20"),
                                  encoding="utf-8")
    (root / "test_shop.py").write_text(TEST_SHOP.replace("), 15)", "), 20)"),
                                       encoding="utf-8")
    git(root, "commit", "-qam", "change")
    git(root, "switch", "-q", "main")
    builds = home / run / "builds"
    builds.mkdir(parents=True, exist_ok=True)
    # `judge` needs a frozen list; it reads nothing from it.
    (home / run / "list.json").write_text("{}")
    (home / run / "list.sha256").write_text(hashlib.sha256(b"{}").hexdigest())
    (builds / f"{build_id}.json").write_text(json.dumps(
        {"id": build_id, "repo": str(root), "base_commit": base,
         "branch": f"bench/{build_id}", "item_text": ITEM_TEXT}), encoding="utf-8")
    return state(root)


def judge(home, run, build_id, env, results, arm):
    cmd = [sys.executable, str(BENCH), "judge", build_id, "--run", run,
           "--timeout", str(SESSION_LIMIT_SEC),
           "--model", os.environ.get("CEPA_REAL_CLAUDE_MODEL", "sonnet")]
    try:
        # The bench ends the session itself; the margin is for its cleanup.
        p = subprocess.run(cmd, capture_output=True, text=True, env=env,
                           stdin=subprocess.DEVNULL, timeout=SESSION_LIMIT_SEC + 60)
        results[arm] = (p.returncode, p.stdout + p.stderr)
    except subprocess.TimeoutExpired:
        results[arm] = (None, "the bench itself did not return")


def test_bench_judge_with_the_real_claude():
    if os.environ.get("CEPA_SKIP_REAL_CLAUDE") == "1":
        print("  ok  CS-1 pulado de propósito (CEPA_SKIP_REAL_CLAUDE=1)")
        return
    if not shutil.which("claude"):
        print("  ok  CS-1 pulado: sem `claude` no PATH")
        return
    keep = "--keep" in sys.argv
    # Under /tmp, not $TMPDIR: the judgment of a red run has to survive.
    tmp = Path(tempfile.mkdtemp(prefix="cs1-bench-judge-", dir="/tmp"))
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("CEPA_") or k.startswith("CEPA_REAL_CLAUDE_")}
    env["CEPA_BENCH_HOME"] = str(tmp / "home")
    # The bench points the session at the judgment dir; this covers the rest.
    env["CEPA_TELEMETRY_DIR"] = str(tmp / "telemetry")
    try:
        cases, results, threads = {}, {}, []
        for arm, topology in ARMS:
            build_id = f"cs1-{arm}-{os.getpid()}"
            root = tmp / arm / "shop"
            before = build_fixture(root, tmp / "home", arm, build_id, topology)
            cases[arm] = (root, build_id, topology, before)
            threads.append(threading.Thread(
                target=judge, args=(tmp / "home", arm, build_id, env, results, arm)))
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        for arm, (root, build_id, topology, before) in cases.items():
            label = f"CS-1 [{arm}]"
            rc, out = results.get(arm, (None, "the thread died"))
            jdir = tmp / "home" / arm / "judgments" / build_id / "1"
            path = jdir / "judgment.json"
            record = json.loads(path.read_text()) if path.is_file() else {}
            check(f"{label}: bench judge exits 0", rc == 0,
                  f"rc={rc}; {out}; dir {jdir}")
            check(f"{label}: the verdict is in the closed set",
                  record.get("verdict") in ("proven", "unproven", "needs-human"),
                  f"{record.get('verdict')!r}; dir {jdir}")
            hooks = record.get("hooks_loaded", [])
            for guard in ("proof-verdict-guard", "proof-isolate-guard"):
                check(f"{label}: {guard} was loaded",
                      any(h.endswith(f":{guard}.py") for h in hooks),
                      f"{hooks}; dir {jdir}")
            check(f"{label}: the topology is recorded",
                  "topology" in record
                  and record["topology"] == (topology.strip() if topology else None),
                  f"{record.get('topology')!r}")
            after = state(root)
            check(f"{label}: main tree clean and branches unchanged",
                  after == before and after[2] == "", f"{before}\n{after}")
            listed = git(root, "worktree", "list", "--porcelain")
            check(f"{label}: no worktree or clone left behind",
                  listed.count("worktree ") == 1
                  and not Path(f"/tmp/proof-{build_id}").exists()
                  and not list(Path("/tmp/cepa-bench").glob(f"{build_id}-*")),
                  listed)
    finally:
        if keep or FAILURES:
            print(f"  (mantido: {tmp})")
        else:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    test_bench_judge_with_the_real_claude()
    print(f"\n{len(FAILURES)} failure(s)" if FAILURES else "\nall green")
    sys.exit(1 if FAILURES else 0)
