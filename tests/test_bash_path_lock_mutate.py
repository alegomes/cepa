#!/usr/bin/env python3
"""bash-path-lock: the one `cepa` command a locked agent may run (CS-12).

`build-hex:proof-reviewer` runs `cepa mutate <item>` from the project root as
its first step (docs/spec/mechanical-mutation-before-the-agent.md). Every other
shape of `cepa`, and every other agent, stays denied in bucket 4.

The cases run the generated build-hex hook as a subprocess.

No dependencies - run with `python3 tests/test_bash_path_lock_mutate.py`.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from _isolated_telemetry import isolate

isolate()

REPO = Path(__file__).resolve().parent.parent
HOOK = REPO / "build-hex" / "hooks" / "bash-path-lock.py"
PROVER = "build-hex:proof-reviewer"
FAILURES = []


def check(label, cond, detail=""):
    if cond:
        print(f"  ok  {label}")
    else:
        FAILURES.append(label)
        print(f"FAIL  {label}  {detail}")


def run(command, cwd, agent=PROVER):
    payload = {"tool_name": "Bash", "tool_input": {"command": command},
               "agent_type": agent, "cwd": str(cwd)}
    env = {k: v for k, v in os.environ.items() if k != "CEPA_BASHLOCK_ENFORCE"}
    p = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload),
                       capture_output=True, text=True, cwd=str(cwd), env=env)
    return p.returncode, p.stderr


ALLOW = [
    "cepa mutate CS-12",
    "cepa mutate WEGO-1698 --queue billing",
    "cepa mutate CS-12 --queue=mechanical-mutation-before-the-agent",
    "cepa mutate CS-12 --max 10",
    "cepa mutate CS-12 --max=10",
    "cepa mutate CS-12 --json",
    "cepa mutate --json --queue q --max 5 CS-12",
    "cepa mutate CS-12 2>&1 | tail -40",
    "cepa mutate CS-12 > /tmp/mutate.log; echo $?",
]

DENY = [
    # the subcommand
    ("other subcommand", "cepa queue finish CS-12"),
    ("run", "cepa run decide"),
    ("bare cepa", "cepa"),
    ("flag before mutate", "cepa --json mutate CS-12"),
    ("mutate not first", "cepa decide mutate"),
    ("cepa-mutate as the verb", "cepa-mutate CS-12"),
    ("cepa by a system path", "/usr/local/bin/cepa mutate CS-12"),
    # exactly `mutate`: `cepa` hands an unknown word and an argument to its session starter
    ("prefix", "cepa mut CS-12"),
    ("longer word", "cepa mutatex CS-12"),
    ("suffix match", "cepa xmutate CS-12"),
    ("case", "cepa MUTATE CS-12"),
    ("empty", "cepa '' CS-12"),
    # the arguments
    ("--repo", "cepa mutate CS-12 --repo /tmp/x"),
    ("--repo=", "cepa mutate CS-12 --repo=/tmp/x"),
    ("--repo with a number", "cepa mutate CS-12 --repo 5"),
    ("unknown flag", "cepa mutate CS-12 --force"),
    ("unknown flag as the item", "cepa mutate --force"),
    ("abbreviated flag", "cepa mutate CS-12 --que billing"),
    ("abbreviated flag with a number", "cepa mutate CS-12 --que 5"),
    ("--json with a value", "cepa mutate CS-12 --json=1"),
    ("no item", "cepa mutate"),
    ("no item, only flags", "cepa mutate --json"),
    ("two items", "cepa mutate CS-12 CS-13"),
    ("item with a slash", "cepa mutate ../CS-12"),
    ("item with ..", "cepa mutate CS..12"),
    ("item with an inner slash", "cepa mutate a/b"),
    ("item starting with a dot", "cepa mutate .x"),
    ("item with a glob", "cepa mutate CS-*"),
    ("unknown value", "cepa mutate $ZZ_CEPA_UNSET"),
    ("unknown value of a flag", "cepa mutate CS-12 --queue $ZZ_CEPA_UNSET"),
    ("--queue without a value", "cepa mutate CS-12 --queue"),
    ("--queue= empty", "cepa mutate CS-12 --queue="),
    ("--queue with a path", "cepa mutate CS-12 --queue ../x"),
    ("--queue with ..", "cepa mutate CS-12 --queue a..b"),
    ("--max without a value", "cepa mutate CS-12 --max"),
    ("--max not a number", "cepa mutate CS-12 --max ten"),
    # nothing may come before it: environment
    ("PATH prefix", "PATH=/tmp/x cepa mutate CS-12"),
    ("PYTHONPATH prefix", "PYTHONPATH=/tmp/x cepa mutate CS-12"),
    ("env wrapper", "env PYTHONPATH=/tmp/x cepa mutate CS-12"),
    ("export before", "export PYTHONPATH=/tmp/x && cepa mutate CS-12"),
    ("export before, in a substitution",
     "export PYTHONPATH=/tmp/x; echo $(cepa mutate CS-12)"),
    ("first of a substitution", "echo $(cepa mutate CS-12)"),
    ("after another segment", "ls && cepa mutate CS-12"),
    ("after a cd", "cd /tmp; cepa mutate CS-12"),
    # redirections out of the lane
    ("redirect into source", "cepa mutate CS-12 > domain/src/main/java/F.java"),
    ("tee into source", "cepa mutate CS-12 | tee domain/src/main/java/F.java"),
]


def main():
    root = Path(tempfile.mkdtemp(prefix="cepa-lock-mutate-")).resolve()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    for command in ALLOW:
        rc, err = run(command, root)
        check(f"allow: {command}", rc == 0, err[:300])
    for label, command in DENY:
        rc, err = run(command, root)
        check(f"deny: {label}", rc == 2, f"rc={rc} {command}")
    others = [f"build-hex:{f.stem}"
              for f in sorted((REPO / "build-hex" / "agents").glob("*.md"))
              if f"build-hex:{f.stem}" != PROVER]
    expected = {"build-hex:code-reviewer", "build-hex:security-reviewer",
                "build-hex:qa-engineer"}
    check("the agent list was read from build-hex/agents",
          expected <= set(others), f"got {others}")
    # Made-up name that ends like the prover's: the role must match exactly.
    for agent in others + ["build-hex:ui-proof-reviewer"]:
        rc, _ = run("cepa mutate CS-12", root, agent)
        check(f"deny: {agent}", rc == 2, f"rc={rc}")
    rc, err = run("cepa queue status", root)
    check("another cepa command is bucket 4",
          "`cepa` não está na lista de verbos inocentes" in err, err[:300])
    print(f"\n{len(FAILURES)} failure(s)")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
