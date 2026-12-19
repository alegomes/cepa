#!/usr/bin/env python3
"""path-lock and bash-path-lock take the project root from git, not from the cwd.

No dependencies — run with `python3 tests/test_path_lock_root_from_git.py`
(or `tests/run-all.sh --quick test_path_lock_root_from_git`). Exits non-zero
on failure.

## Episode fb-20261123-2 (2026-11-23)

Both locks took the project root from the payload `cwd`. Claude Code keeps the
shell's directory between Bash calls, so after the orchestrator ran `cd` into
a subfolder the `cwd` WAS the subfolder, and the locks judged every path
relative to it: `docs/proof/X.yaml`, written from `<root>/docs`, became
`proof/X.yaml`, which matches no lane, and the engineering-lead spent ~9
minutes on a denial for a file in its own lane. The same mistake also opened
a hole: from `<root>/docs`, a file at `<root>/src/...` was "outside the root"
and passed unjudged.

The fix: the root is `git rev-parse --show-toplevel` of the cwd (the cwd itself
when it is not inside git), and the Bash lock starts reading the line in the
real cwd, so relative paths still resolve where the shell runs them.

## Episode fb-20261211-1 (2026-12-11)

18 denials to the proof-reviewer in one run: `cd /tmp/proof-X; git checkout --
.` and `sed -i` in its disposable worktree were judged as writes in the root,
because after `;`/newline the lock assumes the `cd` may have failed, and the
`cd` into a worktree of the SAME repository never counted as certain. Now, for
the proof-reviewer only (the agent the no-worktree-in-run hook lets open that
copy), a first-segment `cd` into a REGISTERED worktree of this repository,
outside the root, counts as certain like a `cd` into another repository.
Every other agent keeps the conservative reading
(test_bash_path_lock_other_repo.py pins that), and a line that cites the root
is still judged.

## Perturbation

1. In each `*/hooks/path-lock.py`, make `project_root_from` return
   `Path(cwd).resolve()`: the "subpasta" cases turn red.
2. In `common/hooks/_templates/bash-path-lock.py.tmpl`, drop the
   `_is_proof_copy` clause of `_cd_cannot_fail`, regenerate with
   `python3 bin/gen-locks.py --write`: the proof-reviewer "libera" cases turn red.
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

# (topology dir, agent, a file inside the agent's lane, relative to the root)
LANES = [
    ("build-hex", "proof-reviewer", "docs/proof/X.yaml"),
    ("build-team", "validation-lead", "docs/validation/X.yaml"),
    ("design", "ux-architect", "docs/design/x.md"),
    ("discovery", "user-researcher", "docs/discovery/K-1/x.md"),
    ("docs-topology", "doc-author", "docs/how-to/x.md"),
    ("marketing", "copywriter", "docs/marketing/k/pecas/x.md"),
]

FAILURES = []


def check(label, cond, detail=""):
    if cond:
        print(f"  ok  {label}")
    else:
        FAILURES.append(label)
        print(f"FAIL  {label}  {detail}")


def git(*args, cwd):
    subprocess.run(["git", *args], cwd=str(cwd), check=True,
                   capture_output=True, text=True)


def make_repo(prefix):
    root = Path(tempfile.mkdtemp(prefix=prefix)).resolve()
    git("init", "-q", cwd=root)
    git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q",
        "--allow-empty", "-m", "init", cwd=root)
    return root


def plugin_of(topo: str) -> str:
    return json.loads((REPO / topo / ".claude-plugin" / "plugin.json")
                      .read_text(encoding="utf-8"))["name"]


def hook_run(hook, payload):
    env = dict(os.environ)
    env.pop("CEPA_BASHLOCK_ENFORCE", None)
    p = subprocess.run([sys.executable, str(hook)], input=json.dumps(payload),
                       capture_output=True, text=True, env=env, timeout=60)
    return p.returncode, p.stderr


def write(topo, agent, file_path, cwd):
    return hook_run(REPO / topo / "hooks" / "path-lock.py", {
        "tool_name": "Write",
        "tool_input": {"file_path": str(file_path), "content": "x"},
        "agent_type": f"{plugin_of(topo)}:{agent}",
        "cwd": str(cwd),
    })


def bash(topo, agent, command, cwd):
    return hook_run(REPO / topo / "hooks" / "bash-path-lock.py", {
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "agent_type": f"{plugin_of(topo)}:{agent}",
        "cwd": str(cwd),
    })


def expect(label, got, want):
    rc, err = got
    verb = "libera" if want == 0 else "nega"
    check(f"{verb}: {label}", rc == want and "erro interno" not in err,
          f"exit={rc} (esperado {want}) stderr={err.strip()[:300]!r}")


def check_subfolder_cwd(a):
    """fb-20261123-2: the shell sits in <root>/docs; the lanes are still the root's."""
    docs = a / "docs"
    docs.mkdir(exist_ok=True)
    for topo, agent, lane in LANES:
        tag = f"[{topo:13}]"
        in_lane = a / lane
        rel_from_docs = os.path.relpath(in_lane, docs)
        expect(f"{tag} subpasta: Write no caminho da pista",
               write(topo, agent, in_lane, docs), 0)
        expect(f"{tag} subpasta: Bash escreve na pista por caminho relativo",
               bash(topo, agent, f"cat > {rel_from_docs} <<'EOF'\nx\nEOF", docs), 0)
        expect(f"{tag} subpasta: Write fora da pista, acima do cwd, é julgado",
               write(topo, agent, a / "zz" / "evil.txt", docs), 2)
        expect(f"{tag} subpasta: Bash escreve fora da pista, acima do cwd",
               bash(topo, agent, "cat > ../zz/evil.txt <<'EOF'\nx\nEOF", docs), 2)
        # control: the session root itself behaves as before
        expect(f"{tag} raiz: Bash escreve na pista", bash(
            topo, agent, f"cat > {lane} <<'EOF'\nx\nEOF", a), 0)


def check_monorepo_subproject():
    """A project in a subfolder of the git repo, declared by its own marker:
    from a folder below it, the root is the subproject, not the git toplevel
    (the layout test_worker_consent_channel.py pins for build-hex.yaml)."""
    m = make_repo("plr-mono-")
    svc = m / "svc"
    (svc / ".claude").mkdir(parents=True)
    (svc / ".claude" / "topology").write_text("build-hex\n", encoding="utf-8")
    (svc / "docs").mkdir()
    expect("[build-hex    ] monorepo: pasta abaixo do subprojeto, pista do subprojeto",
           bash("build-hex", "proof-reviewer",
                "cat > proof/X.yaml <<'EOF'\nx\nEOF", svc / "docs"), 0)
    expect("[build-hex    ] monorepo: Write na pista do subprojeto",
           write("build-hex", "proof-reviewer", svc / "docs" / "proof" / "X.yaml",
                 svc / "docs"), 0)

def check_non_git_cwd():
    """Outside git the root is the cwd, as before (nothing to ask git)."""
    plain = Path(tempfile.mkdtemp(prefix="plr-plain-")).resolve()
    expect("[build-hex    ] fora de git: a raiz continua sendo o cwd",
           write("build-hex", "proof-reviewer", plain / "src" / "X.java", plain), 2)


def check_proof_copy(a):
    """fb-20261211-1: the proof-reviewer's disposable worktree after `;`/newline."""
    copy = Path(tempfile.mkdtemp(prefix="plr-proof-")).resolve() / "red"
    git("worktree", "add", "-q", "--detach", str(copy), "HEAD", cwd=a)
    tmp = Path(tempfile.mkdtemp(prefix="plr-tmp-")).resolve()   # not a worktree
    pr = ("build-hex", "proof-reviewer")
    allow = [
        ("cd na cópia; git checkout -- .", f"cd {copy}; git checkout -- ."),
        ("cd na cópia, sed -i na linha seguinte",
         f"cd {copy}\nsed -i '' 's/a/b/' src/X.java"),
        ("cd na cópia; teste roda depois de reverter",
         f"cd {copy}; git checkout -- .; python3 -m pytest -q"),
    ]
    deny = [
        ("sed -i na raiz, sem cd", "sed -i '' 's/a/b/' src/X.java"),
        ("git checkout -- . na raiz, sem cd", "git checkout -- ."),
        ("cd na cópia; escrita que cita a raiz",
         f"cd {copy}; sed -i '' 's/a/b/' {a}/src/X.java"),
        ("cd em /tmp que não é worktree segue conservador",
         f"cd {tmp}; sed -i '' 's/a/b/' src/X.java"),
        ("cd na cópia não é o primeiro segmento",
         f"true; cd {copy}; sed -i '' 's/a/b/' src/X.java"),
    ]
    for label, cmd in allow:
        expect(f"[build-hex    ] proof-reviewer: {label}", bash(*pr, cmd, a), 0)
    for label, cmd in deny:
        expect(f"[build-hex    ] proof-reviewer: {label}", bash(*pr, cmd, a), 2)
    # the relaxation is the proof-reviewer's: another agent stays conservative
    expect("[build-hex    ] qa-engineer: cd na cópia; sed -i segue conservador",
           bash("build-hex", "qa-engineer",
                f"cd {copy}\nsed -i '' 's/a/b/' src/X.java", a), 2)


def main():
    a = make_repo("plr-repo-")
    check_subfolder_cwd(a)
    check_monorepo_subproject()
    check_non_git_cwd()
    check_proof_copy(a)
    if FAILURES:
        print(f"\n{len(FAILURES)} falha(s)")
        return 1
    print("\nOK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
