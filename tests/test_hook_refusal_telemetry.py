#!/usr/bin/env python3
"""Every refusal of these hooks leaves a `hook_refusal` event in the ledger.

docs/next-major-version.md, section 5.3, says to count refusals per hook and
port only the hooks that refuse something. On 2026-12-30 the feature inventory
found that these hooks refused in silence, so the count could not be made for
them: no event, no way to tell a lock that works from one that never fires.

Contracts guarded here:
  - in each listed hook, every `sys.exit(2)` (and the Stop hook's
    `"decision": "block"`) has the emit on the line right before it, with the
    hook's own name. A new refusal path added without the event fails here;
  - a real refusal of `jira-write-lock` writes exactly one event, carrying the
    hook name and the repository, and no command text;
  - a call the hook allows writes nothing;
  - `no-direct-main` (review-gate plugin, own mirror of the writer) records too.

No third-party deps: run with `python3 tests/test_hook_refusal_telemetry.py`.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from _isolated_telemetry import isolate

isolate()

REPO = Path(__file__).resolve().parent.parent
COMMON = [
    "write-mode-gate", "refactor-gate", "reflection-gate", "handoff-seeds-gate",
    "session-routine-guard", "decision-altitude-gate", "acceptance-gate",
    "waiver-write-guard", "bounce-reason-gate", "enforcement-guard",
    "summary-nulls-gate", "merge-truth-gate", "validation-owed-gate",
    "jira-write-lock", "jira-create-fields-gate", "spec-readiness-gate",
]

failures = []


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        failures.append(name)


def refusal_lines(text):
    lines = text.split("\n")
    return [(i, lines[i - 1].strip()) for i, l in enumerate(lines)
            if re.match(r"\s+sys\.exit\(2\)\s*$", l) or '"decision": "block"' in l]


for hook in COMMON:
    found = refusal_lines((REPO / "common" / "hooks" / f"{hook}.py").read_text())
    want = f'T.emit("hook_refusal", hook="{hook}")'
    check(f"{hook}: has a refusal path", bool(found))
    bad = [i + 1 for i, prev in found if prev != want]
    check(f"{hook}: every refusal emits hook_refusal", not bad, f"lines {bad}")

found = refusal_lines((REPO / "review-gate" / "hooks" / "no-direct-main.py").read_text())
check("no-direct-main: every refusal emits",
      found and all(prev == 'C.emit_refusal("no-direct-main", cwd)' for _i, prev in found))
jm = (REPO / "common" / "hooks" / "_jiramut.py").read_text()
check("_jiramut.block emits under the calling gate's name",
      'T.emit("hook_refusal", hook=gate, reason="unreadable-jira-call")' in jm)


def run(hook_path, payload, ledger, cwd=None):
    env = dict(os.environ, CEPA_TELEMETRY_DIR=str(ledger))
    r = subprocess.run([sys.executable, str(hook_path)], input=json.dumps(payload),
                       capture_output=True, text=True, env=env, cwd=cwd)
    events = []
    for f in sorted(Path(ledger).glob("events-*.jsonl")):
        events += [json.loads(l) for l in f.read_text().splitlines() if l.strip()]
    return r.returncode, events


with tempfile.TemporaryDirectory() as tmp:
    ledger = Path(tmp) / "ledger"
    ledger.mkdir()
    lock = REPO / "common" / "hooks" / "jira-write-lock.py"
    secret = "twg jira issue transition WEGO-1 Done"
    rc, ev = run(lock, {"tool_name": "Bash", "agent_type": "build-hex:domain-dev",
                        "tool_input": {"command": "ls"}}, ledger)
    check("allowed call: rc 0 and no event", rc == 0 and ev == [], f"rc={rc} ev={ev}")
    rc, ev = run(lock, {"tool_name": "Bash", "agent_type": "build-hex:domain-dev",
                        "tool_input": {"command": secret}}, ledger)
    check("refused call: rc 2", rc == 2, f"rc={rc}")
    check("refused call: exactly one event", len(ev) == 1, f"{ev}")
    if ev:
        check("event names the hook", ev[0].get("event") == "hook_refusal"
              and ev[0].get("hook") == "jira-write-lock", f"{ev[0]}")
        check("event carries the repository", bool(ev[0].get("repo")), f"{ev[0]}")
        check("event carries no command text", "WEGO-1" not in json.dumps(ev[0]))

    # no-direct-main: a repo that uses review-gate, a push to its protected branch
    proj = Path(tmp) / "isol-proj-ndm"
    proj.mkdir()
    git = lambda *a: subprocess.run(["git", "-C", str(proj), *a], capture_output=True, text=True)
    git("init", "-q", "-b", "main")
    git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "x")
    (proj / "review-gate.yaml").write_text("schema_version: 1\nprotected_branch: main\n")
    ledger2 = Path(tmp) / "ledger2"
    ledger2.mkdir()
    rc, ev = run(REPO / "review-gate" / "hooks" / "no-direct-main.py",
                 {"tool_name": "Bash", "cwd": str(proj),
                  "tool_input": {"command": "git push origin main"}}, ledger2, cwd=str(proj))
    check("no-direct-main refuses the direct push", rc == 2, f"rc={rc}")
    check("no-direct-main records it", len(ev) == 1 and ev[0].get("hook") == "no-direct-main"
          and ev[0].get("repo") == "isol-proj-ndm", f"{ev}")

print()
if failures:
    print(f"{len(failures)} FAILED: {failures}")
    sys.exit(1)
print("all ok")
