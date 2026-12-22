#!/usr/bin/env python3
"""docs/assets/collect_numbers.py counts what its docstring says it counts.

Run with `python3 tests/test_collect_numbers.py` (needs PyYAML and git).

The real CLI runs against a synthetic workspace (two git repos with fixed commit
dates, a run log, a board export, a telemetry dir), and both the CSV rows and the
printed figures are compared exactly. Each row and ledger line below names the
rule it proves.
"""

import ast
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "docs" / "assets" / "collect_numbers.py"
QUEUE = ".claude/queues/main/queue.yaml"
# same repo, sorted before and after "main"
ALT, ZED = ".claude/queues/alt/queue.yaml", ".claude/queues/zed/queue.yaml"
# No global or system git config, and nothing inherited that points git elsewhere.
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
ENV.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")

FAILURES = []


def check(name, got, want):
    ok = got == want
    print(f"  {'ok  ' if ok else 'FAIL'} {name}")
    if not ok:
        FAILURES.append(name)
        print(f"       got  {got}\n       want {want}")


def git(repo, *args, day=None):
    env = dict(ENV)
    if day:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = f"{day}T12:00:00+0000"
    subprocess.run(["git", "-C", str(repo), *args], env=env, check=True, capture_output=True)


def new_repo(path):
    path.mkdir(parents=True)
    git(path, "init", "-q")
    for key, value in (("user.name", "t"), ("user.email", "t@example.invalid"),
                       ("commit.gpgsign", "false"), ("core.hooksPath", os.devnull)):
        git(path, "config", key, value)


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def queue(repo, items, rel=QUEUE):
    """items: {id: status} or {id: (status, title)}; JSON is valid YAML."""
    out = []
    for key, v in items.items():
        status, title = v if isinstance(v, tuple) else (v, f"title of {key}")
        out.append({"id": key, "title": title, "status": status})
    write(repo / rel, json.dumps({"items": out}))


def commit(repo, day, items, rel=QUEUE):
    queue(repo, items, rel)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "queue", day=day)


def workspace(ws):
    a, b = ws / "acme-a", ws / "acme-b"
    new_repo(a)
    new_repo(b)

    # `old` is first shown by the plan.yaml that preceded the queue
    commit(a, "2026-03-06", {"old": "pending"}, ".claude/programs/main/plan.yaml")
    ids = ["ACME-1", "ACME-2", "ACME-50", "ACME-51", "old", "copied", "twin",
           "runclosed", "gone", "half", "late", "both", "redo", "reopened", "branched", "dup"]
    items = {k: "pending" for k in ids}
    items["twin"] = ("pending", "Twin A")
    items["dup"] = ("pending", "Dup B")
    commit(a, "2026-03-08", items)
    # one id, three titles in three queues of one repo
    queue(a, {"dup": ("dropped", "Dup A")}, ALT)
    commit(a, "2026-03-09", {"dup": ("pending", "Dup C")}, ZED)
    items.update({"ACME-2": "done", "ACME-50": "done", "old": "done",
                  "runclosed": "done", "gone": "dropped", "half": "dropped",
                  "both": "done", "redo": "done", "reopened": "done"})
    commit(a, "2026-03-10", items)
    # `branched` is closed only by a commit of another branch
    git(a, "checkout", "-q", "-b", "side")
    commit(a, "2026-03-11", {**items, "branched": "done"})
    git(a, "checkout", "-q", "-")
    # `redo` and `reopened` go back to pending; a later commit still showing the
    # others closed does not move their closing date
    items.update({"redo": "pending", "reopened": "pending"})
    commit(a, "2026-03-12", {**items, "ACME-1": "pending"} | {"copied": "blocked"})
    items.update({"copied": "pending", "late": "done", "future": "pending"})
    commit(a, "2026-04-05", items)
    # never committed, no run: no date anywhere
    items.update({"fresh": "pending", "ghost-done": "done", "ghost-drop": "dropped"})
    queue(a, {**items, "branched": "done"})

    commit(b, "2026-03-09", {"ACME-51": ("done", "another title"), "copied": "done",
                             "twin": ("done", "Twin B"), "half": "pending",
                             "both": "done", "redo": "done", "dup": ("pending", "Dup B")})

    log = [{"id": "runclosed", "quando": "2026-03-07T10:00:00", "evento": "item_start"},
           {"id": "runclosed", "quando": "2026-03-15T10:00:00", "evento": "item_end", "status": "done"},
           {"id": "runclosed", "quando": "2026-03-18T10:00:00", "evento": "item_end", "status": "done"},
           {"id": "runclosed", "quando": "2026-03-20T10:00:00", "evento": "item_end", "status": "failed"}]
    write(a / ".claude/queues/main/until/run.jsonl",
          "not json\n" + "".join(json.dumps(e) + "\n" for e in log))

    # outside --repo-prefix: not read
    other = ws / "other"
    new_repo(other)
    commit(other, "2026-03-09", {"elsewhere": "done"})


def board(path):
    def card(n, created, resolved=None, status="Open"):
        return {"key": f"ACME-{n}", "created": f"{created}T09:00:00.000+0000", "status": status,
                "resolutiondate": resolved and f"{resolved}T18:00:00.000+0000"}
    write(path, json.dumps([
        card(1, "2026-03-01", "2026-03-05", "Done"),       # also in a queue: once
        card(2, "2026-03-02"),                             # done in a queue: the board wins
        card(3, "2026-03-03", "2026-03-04", "Trashed"),    # discarded
        card(4, "2026-03-04", "2026-04-02", "Done"),       # resolved after --until: open
        card(5, "2026-04-01"),                             # created after --until: out
        card(6, "2026-02-01", "2026-02-02", "Done"),       # before --since: stays in the CSV
    ]))


def telemetry(path):
    def event(day, repo, card, verdict=None, kind="proof_verdict"):
        e = {"ts": f"2026-{day}T12:00:00", "event": kind, "repo": repo, "card": card}
        if verdict:
            e["verdict"] = verdict
        return e

    def block(day, repo, card):
        return event(day, repo, card, kind="proof_block")

    first = [
        # one line per card, whatever the repo; bounced, proven later
        event("03-02", "acme-a", "ACME-1", "unproven"),
        event("03-03", "acme-b", "ACME-1", "proven"),
        # bounced, never proven, refused
        event("03-04", "acme-a", "ACME-2", "unproven"),
        block("03-05", "acme-a", "ACME-2"),
        # a card only the ledger knows
        event("03-06", "acme-a", "ACME-77", "needs-human"),
        # one line per (id, title): proven in two repos, counted once
        event("03-07", "acme-a", "copied", "proven"),
        event("03-08", "acme-b", "copied", "unproven"),
        block("03-09", "acme-b", "copied"),
        event("03-10", "acme-b", "copied", "proven"),
        # a refusal with no verdict is not a line
        block("03-11", "acme-a", "gone"),
    ]
    second = [
        # the last verdict goes by time, not by file
        event("03-13", "acme-a", "twin", "unproven"),
        # outside the window
        event("02-28", "acme-a", "ACME-4", "unproven"),
        event("04-01", "acme-a", "ACME-4", "proven"),
        block("04-01", "acme-a", "ACME-1"),
        # neither card nor queue item of that repo
        event("03-14", "acme-a", "ui-x", "unproven"),
        event("03-14", "acme-b", "old", "proven"),
        event("03-14", "unrelated", "ui-x", "proven"),
        # not a verdict
        event("03-15", "acme-a", "ACME-6", "maybe"),
        event("03-15", "acme-a", "ACME-6", "proven", kind="something_else"),
    ]
    third = [
        event("03-12", "acme-a", "twin", "proven"),
        # acme-a has `dup` under three titles: the first queue not dropped is "Dup B"
        event("03-16", "acme-b", "dup", "unproven"),
        event("03-17", "acme-a", "dup", "proven"),
        # no repo, empty or missing: written by a test script
        event("03-18", "", "ACME-90", "unproven"),
        block("03-18", "", "ACME-77"),
        {"ts": "2026-03-18T12:00:00", "event": "proof_verdict", "card": "ACME-91", "verdict": "proven"},
        # another type of event whose text passes the '"proof_' prefilter
        event("03-19", "acme-a", "ACME-88", "unproven", kind="proof_started"),
    ]
    for name, events in (("events-1", first), ("events-2", second), ("events-3", third)):
        write(path / f"{name}.jsonl", "".join(json.dumps(e) + "\n" for e in events))


ROWS = """created,outcome,resolved
2026-02-01,done,2026-02-02
2026-03-01,done,2026-03-05
2026-03-02,open,
2026-03-03,discarded,2026-03-04
2026-03-04,open,
2026-03-06,done,2026-03-10
2026-03-07,done,2026-03-18
2026-03-08,discarded,2026-03-10
2026-03-08,done,2026-03-09
2026-03-08,done,2026-03-09
2026-03-08,done,2026-03-09
2026-03-08,done,2026-03-10
2026-03-08,done,2026-03-10
2026-03-08,done,2026-03-11
2026-03-08,open,
2026-03-08,open,
2026-03-08,open,
2026-03-08,open,
2026-03-08,open,
2026-03-09,discarded,2026-03-09
2026-03-09,done,2026-03-09
2026-03-09,open,
2026-03-31,open,
"""


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        workspace(root / "ws")
        board(root / "board.json")
        telemetry(root / "telemetry")
        out = root / "flow.csv"
        run = subprocess.run(
            [sys.executable, str(SCRIPT), "--workspace", str(root / "ws"),
             "--board", str(root / "board.json"), "--card-prefix", "ACME-",
             "--repo-prefix", "acme-", "--discarded", "Trashed",
             "--telemetry", str(root / "telemetry"), "--since", "2026-03-01",
             "--until", "2026-03-31", "--out", str(out)],
            env=ENV, capture_output=True, text=True, timeout=60)
        check("the script exits 0", (run.returncode, run.stderr), (0, ""))
        if run.returncode:
            return
        # exact text, so no key, title or repo name can be in it
        check("CSV rows", out.read_text(), ROWS)

    lines = [line.strip() for line in run.stdout.splitlines()]
    check("flow total by origin", lines[0],
          "flow: 23 = 6 cards on the board + 2 cards seen only in a queue + 19 queue items, "
          "minus what has no date or came after 2026-03-31")
    m = re.fullmatch(r"(\{.*?\}) undated=(\{.*\})", lines[1])
    check("flow outcomes", ast.literal_eval(m[1]), {"done": 11, "open": 9, "discarded": 3})
    check("undated by outcome", ast.literal_eval(m[2]), {"open": 1, "done": 1, "discarded": 1})
    check("proof lines", lines[2], "proof: 6 = 3 cards + 3 queue items")
    check("bounced, and proven later", lines[3],
          "bounced at least once 5 (5/6 = 83%), of which proven later 3")
    check("refused by the hook", lines[4], "'proven' refused by the hook 2 (2/6 = 33%)")
    check("last verdict", ast.literal_eval(lines[5].removeprefix("last verdict ")),
          {"proven": 3, "unproven": 2, "needs-human": 1})
    check("ids that are neither", lines[6],
          "ids in the ledger that are neither card nor queue item: 2")


if __name__ == "__main__":
    main()
    if FAILURES:
        print(f"\n{len(FAILURES)} failure(s)")
        sys.exit(1)
    print("\nall ok")
