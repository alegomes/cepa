#!/usr/bin/env python3
"""`proof-verdict-guard` recomputes the diff behind `proof_level: none`
(docs/spec/proof-proportional-to-risk.md, CS-7, CS-8).

A `proof_level` that is neither `none` nor `full` is refused under any verdict;
a file without the field, or with `full`, is judged as before.

`none` waives the proof, so a `verdict: proven` that declares it is accepted only
when every file of `base_commit..head_commit`, as recorded in the artifact, is
plain markdown. No diff to judge (missing or unknown commit, no repo, git
failing, a name that cannot be decoded, an empty range) is refused too.

The classification is an inline twin of the one in `common/bin/cepa-queue`
(no cross-plugin import); one table of paths runs through both.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from importlib.machinery import SourceFileLoader
from pathlib import Path

from _isolated_telemetry import isolate

isolate()
TMP = Path(tempfile.mkdtemp(prefix="proof-level-guard-")).resolve()
TELE = TMP / "tele"

REPO = Path(__file__).resolve().parent.parent
HOOK = Path(os.environ.get("CEPA_PROOF_GUARD_HOOK")
            or REPO / "build-hex" / "hooks" / "proof-verdict-guard.py")
CEPA_QUEUE = REPO / "common" / "bin" / "cepa-queue"
TAG = "proof_level_none_unbacked"
UNKNOWN = "unknown_proof_level"
FAILURES = []
LAST_RUN = {}  # `file_path` and `cwd` of the latest payload


def check(name, cond, detail=""):
    print(f"  ok  {name}" if cond else f"FAIL  {name}  {detail}")
    if not cond:
        FAILURES.append(name)


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c",
                           "user.name=t", "-c", "commit.gpgsign=false", *args],
                          capture_output=True, text=True, check=True).stdout.strip()


def commit(root, *paths):
    for path in paths:
        p = root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"{path}\n{len(path)}\n")
    git(root, "add", "-f", "--", *paths)
    git(root, "commit", "-qm", "change")
    return git(root, "rev-parse", "HEAD")


def new_repo(name):
    """(root, base commit). The repo has no docs/ directory."""
    root = TMP / name
    root.mkdir()
    git(root, "init", "-q", "-b", "main", ".")
    return root, commit(root, "seed.txt")


def artifact(base=None, head=None, verdict="proven", level="none", extra=""):
    lines = ["schema_version: 2", "card: CS-1", f"verdict: {verdict}"]
    # right below the verdict: an `unproven` has to say why
    # (CS-6 unproven-reasons-reach-the-builder)
    if verdict == "unproven":
        lines.append("unproven_reasons: [vacuous-test]")
    if level is not None:
        lines.append(f"proof_level: {level}")
    if base is not None:
        lines.append(f"base_commit: {base}")
    if head is not None:
        lines.append(f"head_commit: {head}")
    return "\n".join(lines) + "\n" + extra


def ledger():
    return [json.loads(line) for f in sorted(TELE.glob("events-*.jsonl"))
            for line in f.read_text().splitlines()]


def run(root, content, file_path=None, cwd=None, path=None, hook=HOOK,
        timeout=None):
    """The hook as a subprocess, started from an empty directory so that only
    the payload's `cwd` and `file_path` can lead it to the repo."""
    fp = file_path or str(Path(root) / "docs" / "proof" / "CS-1.yaml")
    LAST_RUN.update(file_path=fp, cwd=str(cwd or root))
    payload = json.dumps({"tool_name": "Write", "cwd": str(cwd or root),
                          "tool_input": {"file_path": fp, "content": content}})
    env = dict(os.environ, CEPA_TELEMETRY_DIR=str(TELE))
    (TMP / "elsewhere").mkdir(exist_ok=True)
    if path is not None:
        env["PATH"] = path
    shutil.rmtree(TELE, ignore_errors=True)
    return subprocess.run([sys.executable, str(hook)], input=payload, env=env,
                          capture_output=True, text=True, cwd=str(TMP / "elsewhere"),
                          timeout=timeout)


def refused(name, r, *said):
    head = "[build-hex proof-verdict-guard] BLOCKED: "
    check(f"{name}: refused", r.returncode == 2 and r.stderr.startswith(head),
          f"rc={r.returncode} err={r.stderr[-600:]!r}")
    for piece in said:
        check(f"{name}: says {piece!r}", piece in r.stderr, r.stderr[-600:])
    check(f"{name}: tells what to do", "cepa queue proof-level" in r.stderr,
          r.stderr[-600:])
    tags = [(e.get("event"), e.get("blocked"), e.get("level")) for e in ledger()]
    # an odd form in unreadable YAML leaves no level (CS-10)
    check(f"{name}: telemetry",
          tags in ([("proof_verdict", TAG, "none")], [("proof_verdict", TAG, None)]), tags)


def unknown(name, r, shown, verdict="proven", printed=None):
    """Refused for the value, printed as `shown` between double quotes. The
    message shows the verdict as `printed` when it differs from the declared one.
    The payload's `cwd` must be the repo root: its name is the event's `repo`."""
    refused_head = "[build-hex proof-verdict-guard] BLOCKED: "
    check(f"{name}: refused", r.returncode == 2 and r.stderr.startswith(refused_head),
          f"rc={r.returncode} err={r.stderr[-600:]!r}")
    for piece in (f"BLOCKED: {LAST_RUN['file_path']} declares ",
                  f"(verdict: {verdict if printed is None else printed}), ",
                  f'proof_level: "{shown}', "accepted values: `none`, `full`",
                  "Drop the field or write `proof_level: full` when the full proof ran",
                  "`none` only when `cepa queue proof-level <item>` answers it"):
        check(f"{name}: says {piece!r}", piece in r.stderr, r.stderr[-600:])
    tags = [(e.get("event"), e.get("verdict"), e.get("blocked"), "level" in e,
             e.get("card"), e.get("repo")) for e in ledger()]
    want = ("proof_verdict", verdict, UNKNOWN, False, "CS-1",
            Path(LAST_RUN["cwd"]).name)
    check(f"{name}: telemetry", tags == [want], tags)


def unreadable(name, r, level):
    """Unreadable YAML that is not `proven` or `needs-human` is refused; the
    event still carries the level."""
    check(f"{name}: refused as unreadable",
          r.returncode == 2 and "could not be read as YAML" in r.stderr,
          f"rc={r.returncode} err={r.stderr[-600:]!r}")
    tags = [(e.get("event"), e.get("blocked"), e.get("level")) for e in ledger()]
    check(f"{name}: telemetry",
          tags == [("proof_verdict", "unreadable_proof", level)], tags)


def accepted(name, r):
    check(f"{name}: accepted", r.returncode == 0 and r.stderr == "",
          f"rc={r.returncode} err={r.stderr[-600:]!r}")


# ── the diff has something to prove ─────────────────────────────────────────

def test_code_beside_markdown():
    root, base = new_repo("code")
    head = commit(root, "common/lib/x.py", "docs/x.md")
    refused("code beside markdown", run(root, artifact(base, head)),
            "not-plain-markdown: common/lib/x.py")


def test_prompt_markdown():
    root, base = new_repo("prompt")
    head = commit(root, "build-solo/agents/pair-dev.md")
    refused("a prompt .md", run(root, artifact(base, head)),
            "build-solo/agents/pair-dev.md")


def test_rename_from_code_to_markdown():
    root, _ = new_repo("rename")
    base = commit(root, "common/lib/x.py")
    (root / "docs").mkdir()
    git(root, "mv", "common/lib/x.py", "docs/x.md")
    git(root, "commit", "-qm", "rename")
    head = git(root, "rev-parse", "HEAD")
    refused("rename .py -> docs/.md", run(root, artifact(base, head)),
            "common/lib/x.py")


def test_deleted_code_file():
    root, _ = new_repo("deleted")
    base = commit(root, "common/lib/x.py")
    git(root, "rm", "-q", "common/lib/x.py")
    git(root, "commit", "-qm", "rm")
    head = git(root, "rev-parse", "HEAD")
    refused("deleted code file", run(root, artifact(base, head)),
            "common/lib/x.py")


def test_only_markdown():
    root, base = new_repo("md")
    head = commit(root, "docs/x.md", "README.md")
    check("only markdown: the repo has no docs/proof/", not (root / "docs/proof").exists())
    accepted("only markdown", run(root, artifact(base, head)))
    check("only markdown: telemetry has no blocked tag",
          [e.get("blocked") for e in ledger()] == [None], ledger())
    refused("`None` and padded verdict are normalised",
            run(root, artifact(base, verdict='" Proven "', level='" NONE "')),
            "head_commit")


def test_existing_checks_still_run():
    root, base = new_repo("existing")
    head = commit(root, "docs/x.md")
    r = run(root, artifact(base, head, extra="waiver_proposto: x.yaml\n"))
    check("only markdown: the guard's other checks still block",
          r.returncode == 2 and "waiver_proposto" in r.stderr, r.stderr)


def test_diverged_history():
    """The range is two-dot: what only the base side has counts too."""
    root, _ = new_repo("diverged")
    git(root, "checkout", "-q", "-b", "side")
    base = commit(root, "common/lib/x.py")
    git(root, "checkout", "-q", "main")
    head = commit(root, "docs/x.md")
    refused("code only on the base side", run(root, artifact(base, head)),
            "common/lib/x.py")


# ── no diff to judge ────────────────────────────────────────────────────────

def test_no_diff_to_judge():
    root, base = new_repo("nodiff")
    head = commit(root, "docs/x.md")
    refused("missing base", run(root, artifact(head=head)),
            "`base_commit` is missing")
    refused("missing head", run(root, artifact(base)), "`head_commit` is missing")
    refused("null head", run(root, artifact(base, "~")), "`head_commit` is missing")
    refused("unknown commit", run(root, artifact("0" * 39 + "a", head)),
            "cannot resolve base_commit", "unknown commit")
    refused("unknown head", run(root, artifact(base, "no-such-ref")),
            "cannot resolve head_commit", "no-such-ref")
    refused("a commit value that is a list", run(root, artifact("[a, b]", head)),
            "cannot resolve base_commit")
    refused("an option as a commit", run(root, artifact("--all", head)),
            "cannot resolve base_commit")
    refused("empty diff", run(root, artifact(head, head)), "is empty")
    refused("internal error (NUL in a rev)",
            run(root, artifact('"a\\0b"', head)), "internal error", "ValueError")


def test_not_a_git_repo():
    root = TMP / "plain"
    root.mkdir()
    refused("not a git repo", run(root, artifact("a" * 40, "b" * 40)),
            "not a git repository")


def test_git_cannot_run():
    root, base = new_repo("nogit")
    head = commit(root, "docs/x.md")
    empty = TMP / "empty-path"
    empty.mkdir()
    refused("no git on PATH", run(root, artifact(base, head), path=str(empty)),
            "internal error", "FileNotFoundError")


def failing_git(name, then, verb="diff"):
    """A PATH whose `git <verb>` runs the shell text `then`; the rest is real git."""
    shim = TMP / name
    shim.mkdir()
    (shim / "git").write_text(
        "#!/bin/sh\n"
        f'for a in "$@"; do [ "$a" = {verb} ] && {{ {then}; }}; done\n'
        f'exec {shutil.which("git")} "$@"\n')
    (shim / "git").chmod(0o755)
    return f"{shim}{os.pathsep}{os.environ['PATH']}"


def test_git_diff_fails():
    root, base = new_repo("difffails")
    head = commit(root, "docs/x.md")
    path = failing_git("shim-fail", "echo boom >&2; exit 128")
    refused("git diff failing", run(root, artifact(base, head), path=path),
            "git diff failed: boom")


def test_git_diff_times_out():
    """Takes as long as the hook's own limit on a git call."""
    root, base = new_repo("diffhangs")
    head = commit(root, "docs/x.md")
    path = failing_git("shim-hang", "exec sleep 25")
    refused("git diff hanging", run(root, artifact(base, head), path=path),
            "TimeoutExpired")


def test_submodule_change_hidden_by_config():
    root, base = new_repo("submodule")
    commit(root, "docs/x.md")
    git(root, "update-index", "--add", "--cacheinfo", f"160000,{base},vendor/lib")
    git(root, "commit", "-qm", "gitlink")
    head = git(root, "rev-parse", "HEAD")
    git(root, "config", "diff.ignoreSubmodules", "all")
    refused("a submodule the git config hides",
            run(root, artifact(base, head)), "vendor/lib")


def test_undecodable_name():
    root, base = new_repo("latin1")
    blob = git(root, "rev-parse", "HEAD:seed.txt")
    subprocess.run([b"git", b"-C", os.fsencode(root), b"update-index", b"--add",
                    b"--cacheinfo", b"100644," + blob.encode() + b",docs/\xff.md"],
                   check=True, capture_output=True)
    git(root, "commit", "-qm", "latin1")
    head = git(root, "rev-parse", "HEAD")
    refused("a name that is not UTF-8", run(root, artifact(base, head)),
            "not valid UTF-8")


def test_all_digit_commit_values():
    """YAML reads an unquoted all-digit id as an int: str() gives it back."""
    root, _ = new_repo("digits")
    base = commit(root, "docs/a.md")
    head = commit(root, "common/lib/x.py")
    git(root, "tag", "1234567", base)
    git(root, "tag", "7654321", head)
    refused("int commit values", run(root, artifact(1234567, 7654321)),
            "common/lib/x.py")


# ── the message stays on the lines the guard wrote ──────────────────────────

def escaped(name, r, *said):
    """Refused, with the newline before FORGED printed as `\\n`."""
    refused(name, r, "\\nFORGED", *said)
    forged = [l for l in r.stderr.splitlines() if l.startswith("FORGED")]
    check(f"{name}: no forged line", not forged, r.stderr[-600:])


def test_newline_in_a_commit_value():
    root, base = new_repo("forged-rev")
    head = commit(root, "docs/x.md")
    escaped("newline in base_commit",
            run(root, artifact('"a\\nFORGED"', head)),
            "cannot resolve base_commit `a\\nFORGED`")


def test_newline_in_the_root():
    """`file_path` is relative, so only the root carries the newline."""
    root, base = new_repo("forged\nFORGED-root")
    escaped("newline in the root directory",
            run(root, artifact("0" * 39 + "a", base),
                file_path="docs/proof/CS-1.yaml"),
            "forged\\nFORGED-root cannot resolve")


def test_newline_in_git_stderr():
    root, base = new_repo("forged-stderr")
    head = commit(root, "docs/x.md")
    for verb, said in (("rev-parse", "cannot resolve base_commit"),
                       ("diff", "git diff failed")):
        path = failing_git(f"shim-forged-{verb}",
                           "printf 'boom\\nFORGED\\n' >&2; exit 128", verb)
        escaped(f"two lines of stderr from git {verb}",
                run(root, artifact(base, head), path=path),
                said, "boom\\nFORGED")


def test_newline_in_an_internal_error():
    """No real input gives an exception with a newline: a launcher makes the
    hook's git call raise one."""
    root, base = new_repo("forged-error")
    head = commit(root, "docs/x.md")
    launcher = TMP / "raising-launcher.py"
    launcher.write_text(
        "import runpy, subprocess\n"
        "real = subprocess.run\n"
        "def run(args, *a, **k):\n"
        "    if '--verify' in args:\n"
        "        raise RuntimeError('boom\\nFORGED')\n"
        "    return real(args, *a, **k)\n"
        "subprocess.run = run\n"
        f"runpy.run_path({str(HOOK)!r}, run_name='__main__')\n")
    escaped("newline in an exception",
            run(root, artifact(base, head), hook=launcher),
            "internal error", "RuntimeError: boom\\nFORGED")


# ── which tree git reads ────────────────────────────────────────────────────

def test_relative_file_path():
    root, base = new_repo("relative")
    head = commit(root, "docs/x.md")
    accepted("relative file_path, markdown",
             run(root, artifact(base, head), file_path="docs/proof/CS-1.yaml"))
    head = commit(root, "common/lib/x.py")
    refused("relative file_path, code",
            run(root, artifact(base, head), file_path="docs/proof/CS-1.yaml"),
            "common/lib/x.py")
    refused("relative file_path naming the tree from above",
            run(root, artifact(base, head), cwd=TMP,
                file_path="relative/docs/proof/CS-1.yaml"),
            "common/lib/x.py")


def test_filesystem_root():
    """`/docs/proof/` is judged in `/`, not in the cwd. Only the payload names
    it: nothing is created there."""
    root, base = new_repo("fs-root")
    head = commit(root, "docs/x.md")
    refused("file_path at the filesystem root",
            run(root, artifact(base, head), file_path="/docs/proof/CS-1.yaml"),
            "git in / cannot resolve base_commit")


def test_diff_relative_in_a_subdirectory():
    root, base = new_repo("subdir")
    head = commit(root, "common/lib/x.py", "sub/docs/x.md")
    git(root, "config", "diff.relative", "true")
    (root / "sub" / "docs" / "proof").mkdir(parents=True)
    r = run(root, artifact(base, head),
            file_path=str(root / "sub" / "docs" / "proof" / "CS-1.yaml"))
    refused("diff.relative cannot hide files", r, "common/lib/x.py")


def test_linked_worktree():
    root, base = new_repo("main-clone")
    tree = TMP / "linked"
    git(root, "worktree", "add", "-q", "-b", "item", str(tree))
    head = commit(tree, "docs/x.md")
    accepted("linked worktree, markdown", run(tree, artifact(base, head), cwd=root))
    head = commit(tree, "common/lib/x.py")
    refused("linked worktree, code", run(tree, artifact(base, head), cwd=root),
            "common/lib/x.py")


def test_claude_proof_directory():
    root, base = new_repo("claude-dir")
    head = commit(root, "common/lib/x.py")
    refused(".claude/proof/ is judged too",
            run(root, artifact(base, head),
                file_path=str(root / ".claude" / "proof" / "CS-1.yaml")),
            "common/lib/x.py")


# ── what the check does not touch ───────────────────────────────────────────

def test_other_artifacts_as_before():
    root, _ = new_repo("untouched")
    accepted("no proof_level field", run(root, artifact(level=None)))
    accepted("proof_level: full", run(root, artifact(level="full")))
    unknown("unknown proof_level", run(root, artifact(level="banana")), 'banana"')
    for verdict in ("unproven", "needs-human"):
        accepted(f"verdict {verdict}", run(root, artifact(verdict=verdict)))
    accepted("proof_level nested, not top-level",
             run(root, artifact(level=None, extra="scope:\n  proof_level: none\n")))


def test_unreadable_yaml():
    root, base = new_repo("badyaml")
    head = commit(root, "docs/x.md")
    for level in ("none", '"None"  # waived', "", "# waived", "null", "NULL", "~",
                  ">\n  none", "|\n  none", "!!str none", "&a none"):
        refused(f"unparseable YAML with proof_level {level}",
                run(root, artifact(base, head, level=level, extra="x: [\n")),
                "could not be read as YAML")
    bom = "\ufeffproof_level: none\n" + artifact(base, head, level=None,
                                                  extra="x: [\n")
    refused("unparseable YAML, byte order mark before proof_level",
            run(root, bom), "could not be read as YAML")
    bom = "\ufeffverdict: proven\nproof_level: none\nx: [\n"
    refused("unparseable YAML, byte order mark before verdict",
            run(root, bom), "could not be read as YAML")
    accepted("unparseable YAML without the field",
             run(root, artifact(level=None, extra="x: [\n")))
    for level in ("full", '"full"  # why', "FULL"):
        accepted(f"unparseable YAML, {level}",
                 run(root, artifact(level=level, extra="x: [\n")))
    accepted("unparseable YAML, not proven",
             run(root, artifact(verdict="needs-human", extra="x: [\n")))
    unreadable("unparseable YAML, unproven",
               run(root, artifact(verdict="unproven", extra="x: [\n")), "none")


# ── CS-8: only `none` and `full` are values ─────────────────────────────────

VERDICTS = (("proven", "proven"), ("unproven", "unproven"),
            ("needs-human", "needs-human"), (None, "?"))


def judged(root, level, verdict="proven", extra=""):
    content = artifact(level=level, verdict=str(verdict), extra=extra)
    if verdict is None:
        content = content.replace("verdict: None\n", "")
    return run(root, content)


def test_unknown_value_under_every_verdict():
    root, _ = new_repo("cs8-verdicts")
    for verdict, declared in VERDICTS:
        unknown(f"banana, verdict {declared}", judged(root, "banana", verdict),
                'banana"', declared)


def test_unknown_shapes():
    root, _ = new_repo("cs8-shapes")
    for written, shown in (('""', '"'), ('"  "', '  "'), ("light", 'light"'),
                           ("false", 'False"'), ("0", '0"'), ("[]", '<list>"'),
                           ("[none]", '<list>"'), ("{}", '<dict>"'),
                           ('"null"', 'null"'), ("BANANA", 'BANANA"')):
        unknown(f"proof_level: {written}", judged(root, written, "unproven"),
                shown, "unproven")


def test_accepted_spellings():
    root, _ = new_repo("cs8-spellings")
    for written in ("full", "FULL", '" Full "', '" NONE "', "none", "", "null",
                    "~"):
        accepted(f"not proven, proof_level: {written!r}",
                 judged(root, written, "unproven"))
    accepted("proven, FULL", judged(root, "FULL"))
    for written in ("", "null", "~"):
        refused(f"proven, null proof_level {written!r} is judged as none",
                judged(root, written), "`base_commit` is missing")


def test_unreadable_yaml_values():
    root, _ = new_repo("cs8-badyaml")
    broken = "x: [\n"
    for verdict, declared in VERDICTS:
        unknown(f"unparseable, banana, verdict {declared}",
                judged(root, "banana", verdict, broken), 'banana"', declared)
    unknown("unparseable, quoted word with comment",
            judged(root, '"light"  # why', "unproven", broken), 'light"',
            "unproven")
    for written in ('"None"', "", "# c", "Null", "~", ">\n  banana",
                    "!!str none", '""', "full"):
        accepted(f"unparseable, not proven, {written!r}",
                 judged(root, written, "needs-human", broken))
        r = judged(root, written, "unproven", broken)
        check(f"unparseable, unproven, {written!r}: refused as unreadable",
              r.returncode == 2 and "could not be read as YAML" in r.stderr
              and [e.get("blocked") for e in ledger()] == ["unreadable_proof"],
              f"rc={r.returncode} err={r.stderr[-600:]!r}")
    unknown("unparseable, a second line with the field",
            judged(root, "full", "unproven", "proof_level: banana\n" + broken),
            'banana"', "unproven")


def test_unreadable_yaml_key_and_value_forms():
    root, _ = new_repo("cs8-forms")
    broken = "x: [\n"
    for line, shown in (('"proof_level": banana', "banana"),
                        ("'proof_level': banana", "banana"),
                        ("proof_level : banana", "banana"),
                        ('proof_level: " banana "', "banana"),
                        ("proof_level: not-needed", "not-needed")):
        unknown(f"unparseable, {line}",
                judged(root, None, "unproven", f"{line}\n{broken}"),
                f'{shown}"', "unproven")
    nested = "scope:\n  proof_level: banana\n" + broken
    accepted("unparseable, proof_level under another key",
             judged(root, None, "needs-human", nested))
    unreadable("unparseable, unproven, proof_level under another key",
               judged(root, None, "unproven", nested), "full")


def test_verdict_in_the_message():
    """The verdict comes from the file too: escaped and cut like the value."""
    root, _ = new_repo("cs8-verdict-text")
    r = judged(root, "banana", '"x\\nFORGED"')
    unknown("newline in verdict", r, 'banana"', "x\nforged", "x\\nforged")
    check("newline in verdict: no forged line",
          not any(l.startswith("forged") for l in r.stderr.splitlines()), r.stderr)
    for verdict, printed, how in (("v" * 80, "v" * 80, "80 characters stay whole"),
                                  ("v" * 81, "v" * 80 + "...",
                                   "81 characters are cut")):
        unknown(f"verdict, {how}", judged(root, "banana", verdict), 'banana"',
                verdict, printed)


def test_newline_in_proof_level():
    root, _ = new_repo("cs8-newline")
    r = judged(root, '"a\\nFORGED"')
    unknown("newline in proof_level", r, 'a\\nFORGED"')
    check("newline in proof_level: no forged line",
          not any(l.startswith("FORGED") for l in r.stderr.splitlines()), r.stderr)


def test_value_that_cannot_be_printed():
    """str() of an int this long raises ValueError."""
    root, _ = new_repo("cs8-huge")
    huge = "0x" + "f" * 5000
    for verdict, declared in VERDICTS[:2]:
        unknown(f"huge integer, {declared}",
                judged(root, huge, verdict), "<unprintable ", declared)
    accepted("huge integer in another field, no proof_level",
             judged(root, None, "unproven", f"note: {huge}\n"))


def test_containers_are_named_not_printed():
    root, _ = new_repo("cs8-containers")
    for written, kind in (("[full]", "list"), ("{full: none}", "dict"),
                          ("!!set {full: null}", "set"),
                          ("!!omap [full: 1]", "list"),
                          ("!!pairs [full: 1]", "list")):
        for verdict, declared in VERDICTS[:2]:
            unknown(f"container {written}, {declared}",
                    judged(root, written, verdict), f'<{kind}>"', declared)


def test_alias_bomb():
    """Six levels of nine: about 2.6 MB if it is ever turned into text."""
    root, _ = new_repo("cs8-bomb")
    nodes = ["&a0 [x,x,x,x,x,x,x,x,x]"]
    nodes += [f"&a{i} [{','.join([f'*a{i - 1}'] * 9)}]" for i in range(1, 6)]
    bomb = f"[{', '.join(nodes)}]"
    for written, kind in ((bomb, "list"), (f"{{k: {bomb}}}", "dict")):
        for verdict, declared in VERDICTS[:2]:
            r = run(root, artifact(level=written, verdict=verdict), timeout=60)
            name = f"alias bomb in a {kind}, {declared}"
            check(f"{name}: short stderr", len(r.stderr) < 1000,
                  f"{len(r.stderr)} characters")
            unknown(name, r, f'<{kind}>"', declared)


def test_long_value_is_cut():
    root, _ = new_repo("cs8-long")
    broken = "x: [\n"
    for extra, how in (("", "parsed"), (broken, "unparseable")):
        unknown(f"{how}, 80 characters stay whole",
                judged(root, "a" * 80, "unproven", extra), "a" * 80 + '"',
                "unproven")
        unknown(f"{how}, 81 characters are cut",
                judged(root, "a" * 80 + "b", "unproven", extra),
                "a" * 80 + '..."', "unproven")
    unknown("cut before escaping",
            judged(root, '"' + "a" * 79 + '\\nbbbb"', "unproven"),
            "a" * 79 + '\\n..."', "unproven")


def levels(body):
    return "levels:\n" + body


def test_earlier_refusals_come_first():
    root, _ = new_repo("cs8-order")
    for tag, said, body in (
            ("unknown_level_name", "l2_external_coverage",
             "  l2_external_coverage:\n    status: pass\n"),
            ("l2_waived_unbacked", "no file to cover",
             "  l2_coverage:\n    status: waived\n"),
            ("l4_waived_unbacked", "with no findings",
             "  l4_adversarial_input:\n    status: waived\n")):
        r = judged(root, "banana", extra=levels(body))
        tags = [e.get("blocked") for e in ledger()]
        check(f"order: {tag} before proof_level",
              r.returncode == 2 and said in r.stderr and "banana" not in r.stderr
              and tags == [tag], f"{r.returncode} {tags} {r.stderr[-600:]!r}")
    unknown("order: proof_level before the status checks",
            judged(root, "banana",
                   extra=levels("  l2_coverage:\n    status: skipped\n")),
            'banana"')


def test_absent_and_full_are_judged_alike():
    root, _ = new_repo("cs8-alike")
    clean = levels("  l2_coverage:\n    status: pass\n")
    skipped = levels("  l2_coverage:\n    status: gap\n")
    cases = (
        ("clean levels", 0, "", "proven", clean),
        ("skipped level", 2, "forbid it", "proven", skipped),
        ("skipped level, needs-human", 0, "", "needs-human", skipped),
        ("unknown status", 2, "closed enum", "proven",
         levels("  l2_coverage:\n    status: banana\n")),
        ("bad level name", 2, "conjunto fechado", "unproven",
         levels("  l9:\n    status: pass\n")),
        ("double", 2, "substituted_by_double", "proven",
         "scope:\n  changed_classes:\n    - class: a.B\n"),
        ("waiver", 2, "waiver_proposto", "proven", "waiver_proposto: x.yaml\n"),
    )
    for name, code, said, verdict, extra in cases:
        a, b = (judged(root, level, verdict, extra) for level in (None, "full"))
        check(f"alike: {name}: rc {code}", (a.returncode, b.returncode) == (code, code),
              f"{a.returncode} {b.returncode} {b.stderr[-600:]!r}")
        check(f"alike: {name}: same stderr", a.stderr == b.stderr and said in a.stderr,
              f"{a.stderr[-300:]!r} != {b.stderr[-300:]!r}")


# ── the twin agrees with the command ────────────────────────────────────────

PATHS = [
    "docs/x.md", "docs/a/b/c.md", "x.md", "README.md", "common/README.md",
    "common/x.md", "common/advisors/lenses.md", "Docs/x.md", "sub/docs/x.md",
    "docs/x.MD", "README.MD", "docs/x.markdown", "docs/x.py", "docs/ui-proof.yaml",
    "common/lib/x.py", "tests/test_x.py", "docs/md", ".md",
    "agents/x.md", "build-solo/agents/pair-dev.md", "common/skills/x/SKILL.md",
    "common/commands/y.md", "agents/README.md", "docs/agents/x.md",
    "docs/Skills/x.md", "docs/COMMANDS/x.md", ".claude/x.md",
    ".claude/README.md", "docs/.Claude/x.md", "CLAUDE.md", "claude.md",
    "docs/Claude.MD.md", "docs/CLAUDE.local.md", "AGENTS.md", "docs/agents.md",
    "Gemini.md", "x/README.md/y.py", "build-team/build-team-topology.md",
    "docs/A-TOPOLOGY.md", "a\nb.py", "a\x1bb.py", "docs/é.md",
]


def test_twin_agrees_with_the_command():
    guard = SourceFileLoader("proof_guard_twin", str(HOOK)).load_module()
    cli = SourceFileLoader("cepa_queue_twin", str(CEPA_QUEUE)).load_module()
    for name in ("is_plain_markdown", "one_line", "classify_proof_level"):
        check(f"twin: the guard has {name}", hasattr(guard, name))
        if not hasattr(guard, name):
            return
    for name in ("PROMPT_NAMES", "PROMPT_DIRS"):
        mine, theirs = set(getattr(guard, name)), set(getattr(cli, name))
        check(f"twin: {name} is the same set", mine == theirs, mine ^ theirs)
    bad = [p for p in PATHS
           if guard.is_plain_markdown(p) != cli.is_plain_markdown(p)]
    check("twin: is_plain_markdown agrees on every path", not bad, bad)
    lists = [[], PATHS, *([p] for p in PATHS), ["docs/x.md", "x.md"]]
    bad = [fs for fs in lists
           if guard.classify_proof_level(fs) != cli.classify_proof_level(fs)]
    check("twin: classify_proof_level agrees on every list", not bad, bad[:3])


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    shutil.rmtree(TMP, ignore_errors=True)
    print(f"\n{len(FAILURES)} failure(s)")
    sys.exit(1 if FAILURES else 0)
