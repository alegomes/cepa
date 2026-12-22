#!/usr/bin/env python3
"""Tests of `common/hooks/proof-isolate-guard.py`.

Why (fb-20261213-1, fb-20261213-2): twice on 2026-12-13 a deliberately broken
version of a script, run by `proof-reviewer` in its throwaway worktree, executed
`kill -- -1` and killed the owner's processes. `cepa-isolate` makes a command
unable to signal outside itself; the proof agents were told in prose to use it,
and the hook now denies a call that runs code in `/tmp/proof-*` or
`/tmp/ui-proof-*` without it, printing the corrected command. Outside a proof
tree nothing changes.

The tests only feed JSON to the hook. No signal is ever sent.

Run with `tests/run-all.sh --quick proof_isolate_guard`.
"""

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOOK = REPO / "common" / "hooks" / "proof-isolate-guard.py"
PLUGIN = REPO / "common" / ".claude-plugin" / "plugin.json"

sys.path.insert(0, str(REPO / "common" / "hooks"))

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def run_hook(command, cwd=None, tool="Bash", raw=None, env_extra=None):
    payload = {"tool_name": tool, "tool_input": {"command": command}}
    if cwd is not None:
        payload["cwd"] = cwd
    env = dict(os.environ)
    env.pop("CEPA_RUN", None)
    env.update(env_extra or {})
    return subprocess.run([sys.executable, str(HOOK)],
                          input=raw if raw is not None else json.dumps(payload),
                          capture_output=True, text=True, env=env)


def denied(command, **kw):
    return run_hook(command, **kw).returncode == 2


def test_is_proof_tree():
    import importlib.util
    spec = importlib.util.spec_from_file_location("pig", HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for p in ("/tmp/proof-KP-4", "/tmp/proof-KP-4/sub/dir",
              "/private/tmp/ui-proof-login", "/tmp/proof-K/../proof-J/x"):
        check(f"is_proof_tree({p})", mod.is_proof_tree(p))
    for p in ("/tmp/other", "/tmp/x/proof-1", "/Users/x/proof-1", "/tmp",
              "/tmp/proof", "relative/proof-1", "/tmp/proof-K/../other", None):
        check(f"not is_proof_tree({p})", not mod.is_proof_tree(p))


def test_refused():
    for cmd, kw in (
            ("cd /tmp/proof-KP-4 && ./mvnw test -Dtest=X", {}),
            ("cd /tmp/proof-KP-4 && python3 tests/test_x.py", {}),
            ("cd /tmp/proof-KP-4 && tests/run-all.sh --quick x", {}),
            ("npm test", {"cwd": "/tmp/proof-KP-4"}),
            ("python3 /tmp/proof-KP-4/tests/test_x.py", {"cwd": "/Users/x/repo"}),
            ("/tmp/proof-K/mvnw -f /tmp/proof-K/pom.xml test", {"cwd": "/Users/x"}),
            ("cd /private/tmp/ui-proof-login && sh -c 'npm run build'", {}),
            ("cd /tmp/proof-K && ./mvnw test 2>&1 | tail -20", {}),
            ("(cd /tmp/proof-K && make test)", {}),
            ("cd /tmp/proof-K && find . -name '*.py' -exec python3 {} \\;", {}),
            ("cd /tmp/proof-K && env FOO=1 ./mvnw test", {}),
            ("cd /tmp/proof-K && pytest -q", {}),
            ("cd /tmp/proof-K && xargs -n1 node < list", {}),
            ("cd /tmp/proof-K && while ./probe; do sleep 1; done", {}),
    ):
        check(f"recusa `{cmd}`", denied(cmd, **kw))
    p = run_hook("cd /tmp/proof-KP-4 && ./mvnw test -Dtest=X")
    check("starts with the tag", p.stderr.startswith("[proof-isolate-guard] BLOCKED:"),
          p.stderr[:120])
    check("message has the exact corrected command",
          "cd /tmp/proof-KP-4 && cepa-isolate -- ./mvnw test -Dtest=X" in p.stderr,
          p.stderr)
    check("message names the incident and the skip rule",
          "kill -- -1" in p.stderr and "NEEDS-HUMAN" in p.stderr
          and "126" in p.stderr and "127" in p.stderr, p.stderr)
    p = run_hook("cd /tmp/proof-K && ./mvnw test 2>&1 | tail -20")
    check("pipe: only the code segment is prefixed",
          "cd /tmp/proof-K && cepa-isolate -- ./mvnw test 2>&1 | tail -20" in p.stderr,
          p.stderr)
    p = run_hook("cd /tmp/proof-K && make a && make b")
    check("two segments are both prefixed",
          "cepa-isolate -- make a && cepa-isolate -- make b" in p.stderr, p.stderr)
    p = run_hook("(cd /tmp/proof-K && make test)")
    check("subshell: prefix goes after the cd",
          "(cd /tmp/proof-K && cepa-isolate -- make test)" in p.stderr, p.stderr)
    p = run_hook("cd /tmp/proof-K && while ./probe; do sleep 1; done")
    check("while: prefix goes after the keyword",
          "while cepa-isolate -- ./probe; do" in p.stderr, p.stderr)
    for cmd, want in (
            ("cd /tmp/proof-K && CI=1 ./t.sh",
             "cd /tmp/proof-K && CI=1 cepa-isolate -- ./t.sh"),
            ("cd /tmp/proof-K && A=1 B=2 ./mvnw test",
             "cd /tmp/proof-K && A=1 B=2 cepa-isolate -- ./mvnw test"),
            ("cd /tmp/proof-K && . ./t.sh",
             "cd /tmp/proof-K && cepa-isolate -- sh -c '. ./t.sh'"),
            ("cd /tmp/proof-K && source ./t.sh",
             "cd /tmp/proof-K && cepa-isolate -- sh -c 'source ./t.sh'"),
            ("cd /tmp/proof-K && . ./t.sh 2>&1 | tail -3",
             "cd /tmp/proof-K && cepa-isolate -- sh -c '. ./t.sh' 2>&1 | tail -3")):
        p = run_hook(cmd)
        check(f"corrected: {cmd}", p.returncode == 2 and f"    {want}\n" in p.stderr,
              p.stderr)
    for cmd, want in (
            ("cd /tmp/proof-K && ./t.sh # don't",
             "cd /tmp/proof-K && cepa-isolate -- ./t.sh # don't"),
            ("cd /tmp/proof-K && ./t.sh # don't\n./t.sh # don't",
             "cd /tmp/proof-K && cepa-isolate -- ./t.sh # don't\n"
             "cepa-isolate -- ./t.sh # don't"),
            ("cd /tmp/proof-K && . ./t.sh # don't",
             "cd /tmp/proof-K && cepa-isolate -- sh -c "
             + shlex.quote(". ./t.sh # don't"))):
        p = run_hook(cmd)
        check(f"corrected: {cmd!r}", p.returncode == 2 and f"    {want}\n" in p.stderr,
              p.stderr)
    p = run_hook("x", cwd="/private/tmp/ui-proof-a", env_extra={})
    check("cwd alone is enough", p.returncode == 2)
    p = run_hook("./run.sh", cwd="/var/folders/zz/T/proof-q",
                 env_extra={"TMPDIR": "/var/folders/zz/T/"})
    check("TMPDIR counts as a temp root", p.returncode == 2, p.stderr)


def test_allowed_with_the_wrapper():
    for cmd in ("cd /tmp/proof-KP-4 && cepa-isolate -- ./mvnw test -Dtest=X",
                "cd /tmp/proof-KP-4 && cepa-isolate -- python3 tests/test_x.py",
                "cd /tmp/proof-K && cepa isolate -- ./mvnw test",
                "cd /tmp/proof-K && /abs/path/common/bin/cepa-isolate -- ./mvnw test",
                "cd /tmp/proof-K && timeout 600 cepa-isolate -- ./mvnw test",
                "cd /tmp/proof-K && cepa-isolate -- ./mvnw test 2>&1 | tail -20",
                "(cd /tmp/proof-K && cepa-isolate -- make test)",
                "cd /private/tmp/ui-proof-login && cepa-isolate -- sh -c 'npm run build'",
                "cepa-isolate -- python3 /tmp/proof-K/tests/test_x.py",
                "cd /tmp/proof-K && cepa-isolate -- find . -exec python3 {} \\;",
                "cd /tmp/proof-K && for f in a b; do cepa-isolate -- ./t $f; done"):
        check(f"passa `{cmd}`", not denied(cmd))


def test_playwright_is_exempt():
    for cmd in ("cd /tmp/ui-proof-login && npx playwright test runs/x.spec.ts",
                "EXTENSION_DIR=/tmp/ui-proof-login/dist npx playwright test runs/x.spec.ts",
                "cd /tmp/ui-proof-login && npx -y playwright test x",
                "cd /tmp/ui-proof-login && npx --yes playwright test x",
                "cd /tmp/ui-proof-login && node_modules/.bin/playwright test x",
                "cd /tmp/ui-proof-login && playwright test --config /tmp/ui-proof-login/p.ts"):
        check(f"passa `{cmd}`", not denied(cmd))
    for cmd in ("cd /tmp/ui-proof-login && npx vite build",
                "cd /tmp/ui-proof-login && npx -y vite build",
                "cd /tmp/ui-proof-login && npx playwrightx test",
                "cd /tmp/ui-proof-login && npm run playwright"):
        check(f"recusa `{cmd}`", denied(cmd))


def test_allowed_safe_programs():
    for cmd in ("git -C /tmp/proof-K checkout abc -- src/X.java",
                "git worktree add /tmp/proof-K HEAD",
                "cd /tmp/proof-K && sed -i '' 's/a/b/' X.java && git diff",
                "cat /tmp/proof-K/x | grep y",
                "git worktree remove --force /tmp/proof-K",
                "rm -rf /tmp/proof-K",
                "cd /tmp/proof-K && find . -name '*.py'",
                "cd /tmp/proof-K && ls -la && pwd"):
        check(f"passa `{cmd}`", not denied(cmd))


def test_nothing_changes_outside_a_proof_tree():
    for cmd, kw in (("./mvnw test", {"cwd": "/Users/x/repo"}),
                    ("python3 tests/test_x.py", {"cwd": "/Users/x/repo"}),
                    ("cd /tmp/other && make test", {}),
                    ("cd /tmp/x/proof-1 && make", {}),
                    ("cd /Users/x/proof-1 && make", {}),
                    ('echo "cd /tmp/proof-K && ./mvnw test"', {}),
                    ("cat <<'EOF'\ncd /tmp/proof-K && ./mvnw test\nEOF", {}),
                    ("git commit -m 'run /tmp/proof-K/x.sh'", {}),
                    ("cd /tmp && ./run.sh", {})):
        check(f"passa `{cmd[:50]}`", not denied(cmd, **kw))


def test_fail_open():
    check("not JSON passes", run_hook("", raw="{nao json").returncode == 0)
    check("empty stdin passes", run_hook("", raw="").returncode == 0)
    check("non-Bash tool passes",
          not denied("cd /tmp/proof-K && ./mvnw test", tool="Edit"))
    p = run_hook("", raw=json.dumps({"tool_name": "Bash", "tool_input": None}))
    check("null tool_input passes", p.returncode == 0, p.stderr)
    p = run_hook("", raw=json.dumps({"tool_name": "Bash",
                                     "tool_input": {"command": ["make"]}}))
    check("non-text command passes", p.returncode == 0, p.stderr)
    check("unbalanced quote passes", not denied("cd /tmp/proof-K && echo 'x"))


def test_registered():
    plugin = json.loads(PLUGIN.read_text(encoding="utf-8"))
    names = [h["command"] for m in plugin["hooks"]["PreToolUse"]
             if m.get("matcher") == "Bash" for h in m["hooks"]]
    check("registered in the common PreToolUse Bash block",
          any("hooks/proof-isolate-guard.py" in c for c in names), names)


def main():
    for fn in (test_is_proof_tree, test_refused, test_allowed_with_the_wrapper,
               test_allowed_safe_programs, test_playwright_is_exempt,
               test_nothing_changes_outside_a_proof_tree, test_fail_open,
               test_registered):
        print(fn.__name__)
        fn()
    print(f"\n{len(FAILURES)} failure(s)")
    sys.exit(1 if FAILURES else 0)


if __name__ == "__main__":
    main()
