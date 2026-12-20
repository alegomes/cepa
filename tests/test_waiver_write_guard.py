#!/usr/bin/env python3
"""Tests of `common/hooks/waiver-write-guard.py`.

Why (BACKLOG "dispensa-escrita-pelo-agente"): `proof-verdict-guard` accepts any
`.claude/waivers/*.yaml` whose required fields are filled, so an agent that
`Write`s one by hand with `autor: alegomes` forges the owner's decision. The
hook denies the write for EVERY agent (main session included) and lets pass
what is not a write: reads, other folders, and the Python API (`waivers.write`,
no literal path on the command line), which is how the legitimate writers work.

Run with `python3 tests/test_waiver_write_guard.py`.
"""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOOK = REPO / "common" / "hooks" / "waiver-write-guard.py"
PLUGIN = REPO / "common" / ".claude-plugin" / "plugin.json"
PROOF_GUARD = REPO / "build-hex" / "hooks" / "proof-verdict-guard.py"

# proof-verdict-guard emits telemetry; keep it out of the real ledger.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _isolated_telemetry import isolate  # noqa: E402

isolate()

FAILURES = []

FORGED = ("motivo: teste cego\nescopo: x\nrazao: porque sim\nautor: alegomes\n"
          "criado_em: 2026-12-19\nrevisit_trigger: 2027-01-31\n")


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def run_hook(tool, tool_input, cwd, agent_type=None, raw=None):
    payload = {"tool_name": tool, "tool_input": tool_input, "cwd": str(cwd)}
    if agent_type is not None:
        payload["agent_type"] = agent_type
    return subprocess.run([sys.executable, str(HOOK)],
                          input=raw if raw is not None else json.dumps(payload),
                          capture_output=True, text=True, timeout=60)


def bash_denied(cmd, cwd, **kw):
    return run_hook("Bash", {"command": cmd}, cwd, **kw).returncode == 2


def test_file_tools(cwd):
    for tool in ("Write", "Edit", "MultiEdit"):
        for agent in (None, "common:some-agent", "Explore"):
            p = run_hook(tool, {"file_path": ".claude/waivers/x.yaml"}, cwd, agent)
            check(f"{tool} em .claude/waivers/ nega (agent={agent})",
                  p.returncode == 2, p.stderr[:200])
    check("caminho absoluto nega",
          run_hook("Write", {"file_path": f"{cwd}/.claude/waivers/x.yaml"},
                   cwd).returncode == 2)
    check("com `..` no meio nega",
          run_hook("Write", {"file_path": ".claude/hooks/../waivers/x.yaml"},
                   cwd).returncode == 2)
    check("NotebookEdit nega",
          run_hook("NotebookEdit", {"notebook_path": ".claude/waivers/n.ipynb"},
                   cwd).returncode == 2)
    for fp in ("docs/x.md", ".claude/queues/q/queue.yaml", "waivers/x.yaml",
               ".claude/waivers-notes.md", "src/.claude-waivers/x.yaml"):
        check(f"Write em {fp} passa",
              run_hook("Write", {"file_path": fp}, cwd).returncode == 0)
    p = run_hook("Write", {"file_path": ".claude/waivers/x.yaml"}, cwd)
    check("a mensagem diz de quem é a dispensa e as duas saídas",
          "do dono" in p.stderr and "waivers.write" in p.stderr
          and "cepa queue answer" in p.stderr and "/board-flow:decide" in p.stderr,
          p.stderr[:500])


def test_bash_writes(cwd):
    for cmd in ("cat > .claude/waivers/x.yaml",
                "echo 'autor: a' >> .claude/waivers/x.yaml",
                "cat > .claude/waivers/x.yaml <<'EOF'\nautor: alegomes\nEOF",
                "echo x | tee .claude/waivers/x.yaml",
                "cp /tmp/x.yaml .claude/waivers/x.yaml",
                "mv /tmp/x.yaml .claude/waivers/",
                "install -m 644 /tmp/x.yaml .claude/waivers/x.yaml",
                "sed -i 's/a/b/' .claude/waivers/x.yaml",
                "dd if=/tmp/x of=.claude/waivers/x.yaml",
                "touch .claude/waivers/x.yaml",
                f"echo x > {cwd}/.claude/waivers/x.yaml",
                "cd .claude && echo x > waivers/x.yaml",
                "cd .claude/waivers && echo x > x.yaml",
                "ls && echo x > .claude/waivers/x.yaml",
                "bash -c 'echo x > .claude/waivers/a.yaml'",
                "sh -c \"printf x | tee .claude/waivers/a.yaml\"",
                "bash -c \"bash -c 'cp /tmp/x .claude/waivers/a.yaml'\"",
                "python3 -c \"open('.claude/waivers/x.yaml','w').write('autor: a')\"",
                "python -c \"open('.claude/waivers/x.yaml','w')\"",
                "perl -e 'open(F,\">.claude/waivers/x.yaml\")'",
                "ruby -e \"File.write('.claude/waivers/x.yaml','a')\"",
                "node -e \"require('fs').writeFileSync('.claude/waivers/x.yaml','a')\"",
                "python3 - <<'EOF'\nopen('.claude/waivers/x.yaml','w')\nEOF",
                "env X=1 python3 -c \"open('.claude/waivers/x.yaml','w')\"",
                "bash -c \"python3 -c \\\"open('.claude/waivers/x.yaml','w')\\\"\""):
        check(f"nega `{cmd[:70]!r}`", bash_denied(cmd, cwd))
    for agent in (None, "common:some-agent", "Explore"):
        check(f"Bash nega para agent={agent}",
              bash_denied("cat > .claude/waivers/x.yaml", cwd, agent_type=agent))


def test_bash_allowed(cwd):
    for cmd in ("cat .claude/waivers/x.yaml",
                "bash -c 'cat .claude/waivers/a.yaml'",
                "sh -c 'ls .claude/waivers | head'",
                "ls .claude/waivers",
                "ls -la .claude/waivers/ | head",
                "grep -rn motivo .claude/waivers",
                "git status --short .claude/waivers",
                "git diff -- .claude/waivers",
                "git log --oneline -- .claude/waivers",
                "cp .claude/waivers/x.yaml /tmp/x.yaml",
                "cat .claude/waivers/x.yaml > /tmp/copy.yaml",
                "echo x > docs/x.md",
                "git commit -m 'doc: .claude/waivers is the owner folder'",
                "git commit -F - <<'MSG'\nfix python3 -c open('.claude/waivers/x')\nMSG",
                "echo \"python3 -c .claude/waivers\"",
                "python3 -c \"print(1)\"",
                "python3 script.py .claude/waivers",
                "python3 -c \"import sys; sys.path.insert(0,'board-flow/bin'); "
                "import waivers; waivers.write(repo='.', reason='r', scope='s', "
                "rationale='x', author='a', revisit_trigger='2027-01-01')\"",
                "python3 - <<'EOF'\nimport waivers\nwaivers.write(repo='.')\nEOF",
                "cepa queue answer cepa dispensa-x sim"):
        check(f"deixa passar `{cmd[:70]!r}`", not bash_denied(cmd, cwd))


def test_fail_open(cwd):
    check("payload ilegível passa",
          run_hook("Bash", {}, cwd, raw="{nope").returncode == 0)
    check("payload vazio passa", run_hook("Bash", {}, cwd, raw="").returncode == 0)
    check("outra ferramenta passa",
          run_hook("Read", {"file_path": ".claude/waivers/x.yaml"},
                   cwd).returncode == 0)
    check("Bash sem comando passa", run_hook("Bash", {}, cwd).returncode == 0)


# Runs the hook's main() with one internal function forced to raise (the shared
# _shellscan.py stays untouched). argv: hook path, what to break.
_BROKEN_SCAN = (
    "import importlib.util, sys\n"
    "spec = importlib.util.spec_from_file_location('wwg', sys.argv[1])\n"
    "m = importlib.util.module_from_spec(spec)\n"
    "spec.loader.exec_module(m)\n"
    "def boom(*a, **k):\n"
    "    raise RuntimeError('scan exploded')\n"
    "if sys.argv[2] == 'scan':\n"
    "    m.S.edited_paths = boom\n"
    "else:\n"
    "    m.inline_forges = boom\n"
    "m.main()\n"
)


def test_scan_error_fails_open(cwd):
    """An internal error in the Bash scan must not surface as a traceback with
    exit 1 on an ordinary command: one stderr line, exit 0. A deny still exits 2."""
    for broken in ("scan", "inline"):
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls -la"},
                              "cwd": str(cwd)})
        p = subprocess.run([sys.executable, "-c", _BROKEN_SCAN, str(HOOK), broken],
                           input=payload, capture_output=True, text=True, timeout=60)
        lines = [ln for ln in p.stderr.splitlines() if ln.strip()]
        check(f"erro interno ({broken}) passa com exit 0", p.returncode == 0,
              f"rc={p.returncode} {p.stderr[:200]}")
        check(f"erro interno ({broken}) avisa em uma linha, sem traceback",
              len(lines) == 1 and lines[0].startswith("[waiver-write-guard]")
              and "allowing" in lines[0] and "Traceback" not in p.stderr,
              p.stderr[:300])
    check("escrita real em .claude/waivers/ segue negada no caminho normal",
          bash_denied("echo x > .claude/waivers/x.yaml", cwd))


def test_end_to_end(cwd):
    """The guard denies exactly the Write that would produce a file that
    `proof-verdict-guard` accepts as a valid waiver."""
    try:
        import yaml  # noqa: F401
    except Exception:
        print("  skip  end-to-end (sem PyYAML)")
        return
    spec = importlib.util.spec_from_file_location("proof_verdict_guard", PROOF_GUARD)
    pvg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pvg)
    wdir = Path(cwd) / ".claude" / "waivers"
    wdir.mkdir(parents=True, exist_ok=True)
    target = wdir / "forjada.yaml"
    check("sem o arquivo, o proof-verdict-guard não vê dispensa",
          not pvg.load_waivers([wdir]))
    p = run_hook("Write", {"file_path": str(target), "content": FORGED}, cwd,
                 agent_type="common:some-agent")
    check("o hook nega o Write da dispensa forjada", p.returncode == 2)
    check("e, negado, o arquivo não existe", not target.exists())
    target.write_text(FORGED)  # what the Write would have produced
    check("o mesmo conteúdo, se escrito, o proof-verdict-guard aceita (o buraco)",
          len(pvg.load_waivers([wdir])) == 1)


def test_symlink_to_waivers(cwd):
    """A folder link to the waivers folder (`atalho -> .claude/waivers`) must not
    be a way around the guard: the target is judged by where it lands, not by
    the words on the command line (which then have no "waivers" in them)."""
    wdir = Path(cwd) / ".claude" / "waivers"
    wdir.mkdir(parents=True, exist_ok=True)
    other = Path(cwd) / "outra"
    other.mkdir(exist_ok=True)
    for name, dest in (("atalho", wdir), ("atalho2", wdir.parent),
                       ("atalho_outro", other)):
        link = Path(cwd) / name
        if not link.is_symlink():
            link.symlink_to(dest, target_is_directory=True)
    for tool, key in (("Write", "file_path"), ("Edit", "file_path"),
                      ("MultiEdit", "file_path"), ("NotebookEdit", "notebook_path")):
        for fp in ("atalho/x.yaml", f"{cwd}/atalho/x.yaml",
                   "atalho2/waivers/x.yaml", f"{cwd}/atalho2/waivers/x.yaml"):
            check(f"{tool} em {fp.replace(str(cwd), '<cwd>')} (link) nega",
                  run_hook(tool, {key: fp}, cwd).returncode == 2)
    for cmd in ("echo x > atalho/x.yaml",
                f"echo x > {cwd}/atalho/x.yaml",
                "echo 'autor: a' >> atalho/x.yaml",
                "echo x | tee atalho/x.yaml",
                "cp /tmp/x.yaml atalho/x.yaml",
                "touch atalho/x.yaml",
                "cd atalho && echo x > x.yaml",
                "bash -c 'echo x > atalho/x.yaml'",
                "bash -c 'cd atalho && echo x > x.yaml'",
                "echo x > atalho2/waivers/x.yaml",
                "cd atalho2 && echo x > waivers/x.yaml"):
        check(f"nega pelo link `{cmd[:60]!r}`", bash_denied(cmd, cwd))
    check("Write por link para outra pasta passa",
          run_hook("Write", {"file_path": "atalho_outro/x.yaml"}, cwd).returncode == 0)
    for cmd in ("cat atalho/x.yaml",
                "ls atalho",
                "cp atalho/x.yaml /tmp/x.yaml",
                "cat atalho/x.yaml > /tmp/copy.yaml",
                "echo x > atalho_outro/x.yaml",
                "cd atalho_outro && echo x > x.yaml"):
        check(f"deixa passar pelo link `{cmd[:60]!r}`", not bash_denied(cmd, cwd))


def test_registered():
    plugin = json.loads(PLUGIN.read_text())
    pre = plugin["hooks"]["PreToolUse"]
    for matcher in ("Bash", "Edit|Write|MultiEdit|NotebookEdit"):
        cmds = [h["command"] for m in pre if m.get("matcher") == matcher
                for h in m["hooks"]]
        check(f"registrado no PreToolUse {matcher}",
              any("waiver-write-guard.py" in c for c in cmds), cmds)
    for m in pre:
        for h in m["hooks"]:
            if "waiver-write-guard.py" in h["command"]:
                name = h["command"].split("hooks/")[1].rstrip('"')
                check(f"o arquivo {name} existe", (HOOK.parent / name).is_file())


def main():
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp).resolve()
        for fn in (test_file_tools, test_bash_writes, test_bash_allowed,
                   test_fail_open, test_scan_error_fails_open, test_end_to_end,
                   test_symlink_to_waivers):
            print(fn.__name__)
            fn(cwd)
    print("test_registered")
    test_registered()
    print(f"\n{len(FAILURES)} falha(s)")
    sys.exit(1 if FAILURES else 0)


if __name__ == "__main__":
    main()
