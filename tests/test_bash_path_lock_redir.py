#!/usr/bin/env python3
"""Regression tests for the bash-path-lock redirect parser.

No third-party deps — run with `python3 tests/test_bash_path_lock_redir.py`.
Exits non-zero on the first failure.

Guards the `>=` false-match: the `>` in the `>=` comparison operator was read
as a redirection, capturing junk like `=/`, `=`, `='` as in-project "write
targets" → exit 2 → any Bash command containing `>=` got falsely blocked. That
silently skipped proof-reviewer perturbations (`sed -i 's/>=/>/'`), which can
let the proof gate emit false-PROVEN. See memory bash-pathlock-ge-falsematch.

The hook is byte-identical across all topologies, so we load and assert every
copy — a fix that misses one topology is still a bug.
"""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from _isolated_telemetry import isolate

isolate()

REPO = Path(__file__).resolve().parent.parent
HOOKS = sorted(REPO.glob("*/hooks/bash-path-lock.py"))


def load(path):
    spec = importlib.util.spec_from_file_location(
        f"bpl_{path.parent.parent.name}", str(path)
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# (label, command, predicate(targets) -> bool, expectation text)
CASES = [
    # --- the >= regression: no junk `=`-shaped target may appear ---
    ("grep for >=",        "grep -n '>=' src/main/java/Foo.java",
     lambda t: t == [],                       "no write target at all"),
    ("arithmetic compare", "[[ $a >= $b ]] && ./mvnw test",
     lambda t: t == [],                       "no write target at all"),
    ("perturb: weaken >=", "sed -i 's/>=/>/' src/main/java/Foo.java",
     lambda t: not any("=" in x for x in t),  "no `=`-junk target (real file target is fine)"),

    # --- legit redirects must still be detected (no over-correction) ---
    ("redirect >",         'echo "x" > out.txt',
     lambda t: "out.txt" in t,                "out.txt detected"),
    ("append >>",          "cat a >> log.txt",
     lambda t: "log.txt" in t,                "log.txt detected"),
    ("stderr 2> excluded", "./mvnw test 2> err.log",
     lambda t: "err.log" not in t,            "2>/stderr is out of scope"),

    # --- `git mv` is a real write (only docs-topology handled it until
    #     2026-08-17; the drift detector in test_lock_copies_drift.py found
    #     the other four letting it through) ---
    ("git mv destination", "git mv docs/old.md docs/new.md",
     lambda t: "docs/new.md" in t,            "destination is the write target"),
    ("git mv out of lane", "git mv README.md ../outside/README.md",
     lambda t: "../outside/README.md" in t,   "escaping the lane is still a target"),
    ("git status is not a write", "git status --short",
     lambda t: t == [],                       "read-only git verbs write nothing"),
    ("git log is not a write", "git log --oneline -3",
     lambda t: t == [],                       "read-only git verbs write nothing"),
    ("git commit is not a file write", "git commit -m 'x'",
     lambda t: t == [],                       "commit writes via git, not the shell"),

    # --- P4 / CS-5: rename counts as a write on BOTH the origin and the
    #     destination — moving a file OUT of a slice's declared surface is a
    #     write to that origin path even when the destination is allowed ---
    ("git mv source", "git mv infrastructure/Foo.java domain/Foo.java",
     lambda t: "infrastructure/Foo.java" in t, "origin is a write target too"),
    ("git mv both paths", "git mv infrastructure/Foo.java domain/Foo.java",
     lambda t: set(t) == {"infrastructure/Foo.java", "domain/Foo.java"},
     "exactly origin + destination, nothing else"),
    ("plain mv source", "mv src/old.py src/new.py",
     lambda t: "src/old.py" in t and "src/new.py" in t,
     "plain `mv` deletes its source too — both paths are targets"),
    ("cp does not delete its source", "cp src/a.py src/b.py",
     lambda t: t == ["src/b.py"],
     "`cp` only reads its source — destination-only, unlike `mv`"),

    # --- the BSD form of `sed -i`: the empty suffix is an OPERAND ---
    #     `sed -i '' 's/a/b/' file` (macOS) leaves the `''` in the list of
    #     non-flags, so the sed SCRIPT became the 1st operand and the
    #     real file came after — `nonflags[1:]` recorded `s/a/b/` as the file
    #     written. Fail-closed, and therefore invisible: the fake target
    #     only blocks MORE. Fixed on 26/08/2026 by filtering the empty token,
    #     and without this case the fix was only seen by the drift detector
    #     — which compares the two sources AGAINST EACH OTHER and would stay green if both
    #     regressed together, which is exactly what restoring an old
    #     branch would do.
    ("sed -i BSD: script is not a file", "sed -i '' 's/a/b/' docs/x.md",
     lambda t: t == ["docs/x.md"],
     "só o arquivo — o script do sed não é alvo de escrita"),
    ("sed -i GNU: script is not a file", "sed -i 's/a/b/' docs/x.md",
     lambda t: t == ["docs/x.md"],
     "a forma GNU já estava certa; fica travada junto"),

    # --- downloading/creating/syncing is also writing ---
    #     Found by the proof-reviewer on 26/08/2026: these four verbs are
    #     statically decidable — the destination is explicit in the argv, as in
    #     `tee`/`dd`/`truncate` — and even so they went silently through the locks.
    ("curl -o", "curl -o src/Foo.java https://e.com/f",
     lambda t: t == ["src/Foo.java"], "o destino do -o é o alvo"),
    ("curl --output=", "curl --output=src/Foo.java https://e.com/f",
     lambda t: t == ["src/Foo.java"], "a forma com = também"),
    ("wget -O", "wget -O src/Foo.java https://e.com/f",
     lambda t: t == ["src/Foo.java"], "o destino do -O é o alvo"),
    ("touch", "touch src/Foo.java src/Bar.java",
     lambda t: set(t) == {"src/Foo.java", "src/Bar.java"},
     "criar arquivo vazio é escrever nele"),
    ("rsync destination", "rsync -a build/ dist/",
     lambda t: t == ["dist/"], "como cp: só o ultimo operando"),
    ("curl sem destino no argv", "curl -sS https://e.com/f | jq .",
     lambda t: t == [],
     "sem -o o destino não está na linha; fora de escopo, não inventar alvo"),
    ("wget sem destino no argv", "wget https://e.com/f",
     lambda t: t == [], "idem — grava com o nome remoto, que o argv não diz"),

    # --- `git checkout -- ` and `git restore` overwrite the file on disk ---
    #     Same effect as the `git mv` above, in the tool already watched: it was
    #     the easiest way to silently revert a file outside the lane.
    ("git checkout ref -- path", "git checkout main -- src/Foo.java",
     lambda t: t == ["src/Foo.java"], "o caminho depois do -- é sobrescrito"),
    ("git checkout -- path", "git checkout -- src/Foo.java src/Bar.java",
     lambda t: set(t) == {"src/Foo.java", "src/Bar.java"}, "todos os caminhos"),
    ("git restore", "git restore src/Foo.java",
     lambda t: t == ["src/Foo.java"], "restore sem -- também escreve"),
    ("git restore --source", "git restore --source=HEAD~2 docs/x.md",
     lambda t: t == ["docs/x.md"], "a flag não vira caminho"),
    ("git checkout branch is not a file write", "git checkout main",
     lambda t: t == [],
     "troca de branch escreve muito, mas não é escrita dirigida a um caminho"),
    ("git checkout -b is not a file write", "git checkout -b session/nova",
     lambda t: t == [], "criar branch não escreve arquivo nenhum"),
]


# A role of each topology that may not write `evil.txt` at the project root.
AGENTS = {
    "build-hex": "qa-engineer",
    "build-team": "qa-engineer",
    "design": "ux-architect",
    "discovery": "user-researcher",
    "docs-topology": "doc-author",
    "marketing": "copywriter",
}

# (label, command, expected exit code of the real hook process)
HOOK_CASES = [
    ("write after a heredoc", "cat <<EOF\nx\nEOF\ntee evil.txt", 2),
    ("write after <<-EOF", "cat <<-EOF\n\tx\n\tEOF\ntee evil.txt", 2),
    ("write after <<'EOF'", "cat <<'EOF'\nx\nEOF\ntee evil.txt", 2),
    ("write after two heredocs", "cat <<A <<B\nx\nA\ny\nB\ntee evil.txt", 2),
    ("write after <<<", "cat <<< x\ntee evil.txt", 2),
    ("write after quoted <<<", "cat <<< 'a b'\ntee evil.txt", 2),
    ("redirect after <<<", "cat <<< x\necho y > evil.txt", 2),
    ("write inside a heredoc body", "cat <<EOF\ntee evil.txt\nEOF\nls", 0),
    ("write inside a here-string word", "cat <<< 'tee evil.txt'\nls", 0),
]


def run_hooks():
    failures = 0
    env = dict(os.environ)
    env.pop("CEPA_BASHLOCK_ENFORCE", None)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        for hook in HOOKS:
            top = hook.parent.parent.name
            plugin = json.loads((hook.parent.parent / ".claude-plugin" / "plugin.json")
                                .read_text(encoding="utf-8"))["name"]
            for label, cmd, want in HOOK_CASES:
                payload = {"tool_name": "Bash", "tool_input": {"command": cmd},
                           "agent_type": f"{plugin}:{AGENTS[top]}", "cwd": str(root)}
                p = subprocess.run([sys.executable, str(hook)], input=json.dumps(payload),
                                   capture_output=True, text=True, env=env, timeout=60)
                if p.returncode == want:
                    print(f"PASS [{top:11}] hook {label:32} -> {p.returncode}")
                else:
                    failures += 1
                    print(f"FAIL [{top:11}] hook {label:32} -> {p.returncode}  (expected: {want})")
    return failures


def main():
    if not HOOKS:
        print("FAIL: no */hooks/bash-path-lock.py found under", REPO)
        return 1

    failures = 0
    for hook in HOOKS:
        top = hook.parent.parent.name
        mod = load(hook)
        for label, cmd, ok, expect in CASES:
            targets, _ = mod.extract_write_targets(cmd)
            if ok(targets):
                print(f"PASS [{top:11}] {label:20} -> {targets}")
            else:
                failures += 1
                print(f"FAIL [{top:11}] {label:20} -> {targets}  (expected: {expect})")

    failures += run_hooks()

    print()
    if failures:
        print(f"{failures} failure(s) across {len(HOOKS)} hook copies")
        return 1
    print(f"All checks passed across {len(HOOKS)} hook copies")
    return 0


if __name__ == "__main__":
    sys.exit(main())
