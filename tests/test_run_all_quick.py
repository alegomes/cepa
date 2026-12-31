#!/usr/bin/env python3
"""`tests/run-all.sh --quick` and the session variables it removes.

Why (BACKLOG "Agentes fecham item sem rodar os testes do repo inteiro"): in an
unattended run, agents closed items without the repo-wide checks, and the
supervisor's full suite (62 to 87 min) went red afterwards. `--quick` runs the
files that carry the marker line `# repo-wide check` (the tests that read the
real repo as a whole: an edit anywhere can turn them red and each takes seconds)
plus the files matching the terms. And the runner removes from the environment
what an agent session adds (CEPA_RUN, CLAUDECODE, CLAUDE_SESSION_ID...), so the
agent's result equals the supervisor's, whose build has none of them.

Each case copies the runner into a scratch repo with fake `test_*.py` files.
Run with `python3 tests/test_run_all_quick.py`.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MARK = "# repo-wide" + " check"   # never a line start in THIS file

failures = 0


def check(name, cond, detail=""):
    global failures
    if cond:
        print(f"ok   {name}")
    else:
        failures += 1
        print(f"FAIL {name}")
        if detail:
            print(detail)


PASS = "import sys\nsys.exit(0)\n"


def scratch(files):
    """A repo with the runner and `files` ({name: body}) under tests/."""
    d = Path(tempfile.mkdtemp(prefix="runall-quick-"))
    (d / "tests").mkdir()
    for n in ("run-all.sh", "_run_with_timeout.py"):
        shutil.copy(ROOT / "tests" / n, d / "tests" / n)
    for n, body in files.items():
        (d / "tests" / n).write_text(body, encoding="utf-8")
    return d


def run(d, *args, env=None):
    e = {k: v for k, v in os.environ.items()
         if k not in ("COLUMNS", "LINES")}
    e.update(env or {})
    r = subprocess.run(["bash", str(d / "tests" / "run-all.sh"), *args],
                       cwd=d, env=e, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def marked(body=PASS):
    return "#!/usr/bin/env python3\n" + MARK + "\n" + body


# ── selection ───────────────────────────────────────────────────────────────
d = scratch({"test_marked.py": marked(), "test_other.py": PASS,
             "test_third.py": PASS})
rc, out = run(d, "--quick")
check("--quick sem termos roda só o marcado", rc == 0
      and "tests/test_marked.py" in out and "test_other" not in out
      and "test_third" not in out and "arquivos rodados: 1 de" in out, out)

rc, out = run(d, "--quick", "third")
check("--quick com termo roda os marcados mais os que casam", rc == 0
      and "test_marked.py" in out and "test_third.py" in out
      and "test_other" not in out and "arquivos rodados: 2 de" in out, out)

rc, out = run(d, "--quick", "marked")
check("termo que casa um arquivo já marcado não o roda duas vezes", rc == 0
      and "arquivos rodados: 1 de" in out, out)

rc, out = run(d, "--quick", "nada-casa-isto")
check("termo que não casa nada é exit 2", rc == 2 and "nada-casa-isto" in out, out)

rc, out = run(d, "--quick", "third", "nada-casa-isto")
check("um termo sem arquivo entre termos válidos também é exit 2",
      rc == 2 and "nada-casa-isto" in out and "tests/test_third.py" not in out, out)

rc, out = run(d, "third")
check("sem --quick o filtro segue como era", rc == 0
      and "test_marked" not in out and "arquivos rodados: 1 de" in out, out)
shutil.rmtree(d)

# the marker is anchored at the line start
d = scratch({"test_indent.py": "#!/usr/bin/env python3\n    " + MARK + "\n" + PASS,
             "test_prose.py": "#!/usr/bin/env python3\nx = '" + MARK + "'\n" + PASS})
rc, out = run(d, "--quick")
check("marcador só vale no começo da linha", rc == 2, out)
check("...e sem arquivo marcado a mensagem diz o marcador", MARK in out, out)
shutil.rmtree(d)

# ── no marked file is an error, never green ─────────────────────────────────
d = scratch({"test_a.py": PASS})
rc, out = run(d, "--quick")
check("nenhum arquivo marcado é exit 2, não verde", rc == 2
      and "tudo verde" not in out, out)
rc, out = run(d, "--quick", "test_a")
check("...mesmo com um termo que casa", rc == 2 and "tudo verde" not in out, out)
shutil.rmtree(d)

# ── a red marked file fails the quick run ───────────────────────────────────
d = scratch({"test_red.py": marked("import sys\nprint('FAIL x')\nsys.exit(1)\n")})
rc, out = run(d, "--quick")
check("arquivo marcado vermelho derruba o --quick", rc == 1
      and "tests/test_red.py" in out, out)
shutil.rmtree(d)

# ── the session variables do not reach the tests ────────────────────────────
STRIPPED = ["CEPA_RUN", "CEPA_UNTIL_RUN", "CEPA_AUTONOMOUS_RUN_ID",
            "CLAUDE_AUTONOMOUS_RUN_ID", "CLAUDECODE", "CLAUDE_PROJECT_DIR",
            "CLAUDE_SESSION_ID", "CLAUDE_EFFORT", "CLAUDE_PID",
            "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_CHILD_SESSION",
            "CLAUDE_CODE_CHILD_NOTES_DIR", "CLAUDE_CODE_ENTRYPOINT",
            "CLAUDE_CODE_EXECPATH", "CLAUDE_CODE_MESSAGING_SOCKET",
            "CLAUDE_CODE_MESSAGING_TOKEN", "CLAUDE_CODE_SESSION_ATTENDED",
            "CLAUDE_CODE_STARTER_READS_FOLDER_SETTINGS",
            "CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS"]
KEPT = ["CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR", "ANTHROPIC_API_KEY"]
probe = ("import os, sys\n"
         f"seen = [v for v in {STRIPPED!r} if v in os.environ]\n"
         f"lost = [v for v in {KEPT!r} if v not in os.environ]\n"
         "print('SEEN', seen, 'LOST', lost)\n"
         "sys.exit(1 if seen or lost else 0)\n")
env = {v: "x" for v in STRIPPED + KEPT}
d = scratch({"test_env.py": marked(probe)})
rc, out = run(d, env=env)
check("run-all tira as variáveis de sessão do agente", rc == 0, out)
rc, out = run(d, "--quick", env=env)
check("--quick também", rc == 0, out)
shutil.rmtree(d)

# ── the real test_state_deposits is marked, and the runner takes it ─────────
# test_state_deposits scans `common/` of the repo it sits in, so the scratch repo
# gets a copy of `common/` next to the real file: if the marker leaves the real
# file, or the runner stops selecting it, this goes red.
d = scratch({})
shutil.copytree(ROOT / "common", d / "common",
                ignore=shutil.ignore_patterns("__pycache__"))
shutil.copy(ROOT / "tests" / "test_state_deposits.py", d / "tests")
for helper in (ROOT / "tests").iterdir():     # sitecustomize, _isolated_telemetry...
    if helper.is_file() and not helper.name.startswith("test_") \
            and not (d / "tests" / helper.name).exists():
        shutil.copy(helper, d / "tests")
(d / "tests" / "test_unmarked.py").write_text(PASS, encoding="utf-8")
rc, out = run(d, "--quick")
check("o test_state_deposits real é selecionado pelo --quick e passa",
      rc == 0 and "tests/test_state_deposits.py" in out
      and "test_unmarked" not in out, out)
shutil.rmtree(d)

# ── the exact set of real files that carry the marker ───────────────────────
# Pinned on purpose: a file that loses its marker silently leaves the agent's
# quick check, and one that gains it makes every `finish --status done` slower.
EXPECTED_MARKED = """
test_async_delegation_specs test_cepa_topology test_commands_catalog
test_commands_english test_component_headers test_decisions_reader
test_default_yes_inject test_docs_skills_header test_env_names_in_english
test_flags_hint_variables test_guiding_thread test_isolated_telemetry
test_leads_prefix_workers test_license_file test_line_ceiling
test_lock_copies_drift test_maestro_removed
test_marketplace_common_description test_messages_use_cepa_sub test_modes_single_source
test_plugin_summary_derived test_prompt_placeholder_hosts test_readme_commands
test_slash_command_rename test_slash_flags_in_english test_state_deposits
test_vendor_copies_drift test_worktree_slice_placeholder
""".split()
real_marked = sorted(
    f.stem for f in (ROOT / "tests").glob("test_*.py")
    if any(ln.startswith(MARK) for ln in
           f.read_text(encoding="utf-8", errors="replace").splitlines()))
check("os arquivos reais com o marcador são exatamente os 28 esperados",
      real_marked == sorted(EXPECTED_MARKED),
      f"The marked set changed. If deliberate, update EXPECTED_MARKED in "
      f"tests/test_run_all_quick.py.\n  added: "
      f"{sorted(set(real_marked) - set(EXPECTED_MARKED))}\n  removed: "
      f"{sorted(set(EXPECTED_MARKED) - set(real_marked))}")
check("...e são 28", len(EXPECTED_MARKED) == 28 and len(real_marked) == 28,
      str(len(real_marked)))

# ── the instruction text of the docs that tell agents what to run ───────────
# Whole instructions, whitespace-normalised (the docs wrap lines). If one is
# reworded on purpose, change it here in the same commit.
def doc(rel):
    return " ".join((ROOT / rel).read_text(encoding="utf-8").split())


PINNED = {
    "common/commands/queue-run.md": [
        "What you DO run before `finish --status done` is the repo's quick check "
        "plus the tests of what changed; in this repo that is `tests/run-all.sh "
        "--quick <terms>`, where the terms are the names of the touched test files.",
        "Go through the runner, never `python3 tests/x.py` alone: the runner "
        "removes the session variables (`CEPA_RUN`, `CLAUDECODE`, "
        "`CLAUDE_SESSION_ID`...) and so is the supervisor's environment",
        "`finish --status done` reruns it itself: red, or past its 540 s ceiling, "
        "and the item is not closed (exit 2, the reason in `finish_recusado`).",
        "give the `finish` call a Bash timeout of 600000. `blocked` and `pending` "
        "do not run it.",
        "The `no-worktree-in-run` hook enforces it: with `CEPA_RUN` set it denies "
        "`git worktree add` (also `git -C x worktree add`) for every agent except "
        "`proof-reviewer` and `ui-proof-reviewer`",
    ],
    "build-solo/commands/plan-build-validate.md": [
        "Inside an unattended run (`CEPA_RUN` set) the full suite belongs to the "
        "supervisor, which runs it after your `finish`: do not run it. Run the "
        "repo's quick check (the line in `.claude/quick-check`, here "
        "`tests/run-all.sh --quick`) plus the tests of what you touched "
        "(`tests/run-all.sh --quick <terms>`), through the runner and not "
        "`python3 tests/x.py`",
        "`cepa-queue finish --status done` reruns the quick check, so allow that "
        "call a Bash timeout of 600000.",
    ],
    "build-solo/commands/reproduce-fix-verify.md": [
        "Inside an unattended run (`CEPA_RUN` set) the full suite belongs to the "
        "supervisor: run the repo's quick check (`.claude/quick-check`, here "
        "`tests/run-all.sh --quick`) plus the tests you touched "
        "(`tests/run-all.sh --quick <terms>`) through the runner, not "
        "`python3 tests/x.py`.",
        "`cepa-queue finish --status done` reruns the quick check; give it a Bash "
        "timeout of 600000.",
    ],
    "docs/cepa-until.md": [
        "`tests/run-all.sh --quick [terms]` runs the test files that carry a line "
        "starting with `# repo-wide check`",
        "`cepa-queue finish <queue> <id> --status done` runs it in the session "
        "root, after the cheap refusals, without the session variables; red, or "
        "past 540 s (`CEPA_QUICK_CHECK_CEILING` shortens it), refuses the close "
        "(exit 2, reason in `finish_recusado`).",
        "`--supervisor`, `blocked` and `pending` skip it.",
        "The `no-worktree-in-run` hook (PreToolUse `Bash`, `common`) denies "
        "`git worktree add` under `CEPA_RUN`, except for `proof-reviewer` and "
        "`ui-proof-reviewer`.",
    ],
    "docs/internals/hooks.md": [
        "### no-worktree-in-run.py (PreToolUse, matcher `Bash`)",
        "With `CEPA_RUN` set (read through `_cepaenv`, so the old `CEPA_UNTIL_RUN` "
        "counts), denies `git worktree add` (also `git -C x worktree add`, "
        "`git -c k=v ...`), except when the payload's `agent_type` is "
        "`proof-reviewer` or `ui-proof-reviewer`",
        "Outside a run it never fires; an internal error allows the call.",
        "Test: `tests/test_no_worktree_in_run.py`.",
    ],
}
for rel, snippets in PINNED.items():
    text = doc(rel)
    for sn in snippets:
        check(f"{rel}: {sn[:60]}...", sn in text,
              f"instruction text missing from {rel}:\n  {sn}")

sys.exit(1 if failures else 0)
