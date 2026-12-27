#!/usr/bin/env python3
"""The `proof_verdict` event carries the proof level and `cepa metrics` shows how
many proofs were waived (CS-10 of docs/spec/proof-proportional-to-risk.md).

Two writers record the level. The guard, on every write of a proof file it sees:
`full` when the file has no `proof_level`, `none` when the field is null or
empty, no `level` at all when the value is not an accepted one. And
`cepa queue proof-level --write`, which writes the waiver without the Write tool,
so the guard never sees it.

`cepa metrics` counts events per repo and level; a refused write (`blocked`) does
not count, and an event without a known level is `unrecorded`.

Every ledger is a throwaway directory (CEPA_TELEMETRY_DIR).

Run: tests/run-all.sh --quick test_cepa_metrics_proof_levels
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from _isolated_telemetry import isolate

isolate()

from test_cepa_metrics_proof_bounces import run as metrics, section, write_ledger  # noqa: E402
from test_proof_level import commit, git, new_repo, queue  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
HOOK = REPO / "build-hex" / "hooks" / "proof-verdict-guard.py"
CEPA_QUEUE = REPO / "common" / "bin" / "cepa-queue"
TITLE = "nível da prova"
FAILURES = []


def check(name, cond, detail=""):
    print(f"  ok  {name}" if cond else f"FAIL  {name}  {detail}")
    if not cond:
        FAILURES.append(name)


def events_of(tele):
    return [json.loads(line) for f in sorted(Path(tele).glob("events-*.jsonl"))
            for line in f.read_text(encoding="utf-8").splitlines()]


def env_with(tele):
    env = {**os.environ, "CEPA_TELEMETRY_DIR": str(tele)}
    env.pop("CEPA_TELEMETRY_DEBUG", None)
    return env


# ── the guard ───────────────────────────────────────────────────────────────

def hook(root, content, tele):
    payload = json.dumps({"tool_name": "Write", "cwd": str(root), "tool_input": {
        "file_path": str(root / "docs" / "proof" / "CS-1.yaml"), "content": content}})
    return subprocess.run([sys.executable, str(HOOK)], input=payload, env=env_with(tele),
                          capture_output=True, text=True, timeout=60)


def hook_event(name, content, code=0, root=None):
    """The single event the guard leaves for `content`, after checking its exit."""
    with tempfile.TemporaryDirectory() as tmp:
        if root is None:
            root, _ = new_repo(tmp)
        tele = Path(tmp) / "tele"
        r = hook(root, content, tele)
        events = events_of(tele)
    check(f"{name}: exit {code}", r.returncode == code, f"rc={r.returncode} {r.stderr[-500:]!r}")
    check(f"{name}: one proof_verdict event",
          [e.get("event") for e in events] == ["proof_verdict"], events)
    return events[0] if len(events) == 1 else {}


def level_is(name, content, want, code=0):
    e = hook_event(name, content, code)
    check(f"{name}: level {want}",
          e.get("level") == want if want else (bool(e) and "level" not in e), e)
    return e


# an `unproven` has to say why (CS-6 unproven-reasons-reach-the-builder)
UNPROVEN = "verdict: unproven\nunproven_reasons: [vacuous-test]\n"


def test_hook_accepted_waiver():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        commit(root, "docs/x.md")
        head = git(root, "rev-parse", "HEAD")
        e = hook_event("legit none file",
                       f"card: CS-1\nverdict: proven\nproof_level: none\n"
                       f"base_commit: {base}\nhead_commit: {head}\n", root=root)
    check("legit none file: level none, not blocked",
          e.get("level") == "none" and "blocked" not in e and e.get("verdict") == "proven", e)


def test_hook_levels_from_yaml():
    level_is("proven without the field", "verdict: proven\n", "full")
    level_is("unproven without the field", UNPROVEN, "full")
    level_is("full", "verdict: proven\nproof_level: full\n", "full")
    level_is("null", UNPROVEN + "proof_level: null\n", "none")
    level_is("empty", UNPROVEN + "proof_level:\n", "none")
    level_is("case and space", UNPROVEN + 'proof_level: " NONE "\n', "none")
    level_is("capitalized full", "verdict: proven\nproof_level: Full\n", "full")


def test_hook_unknown_value_has_no_level():
    for label, value in (("word", "banana"), ("list", "[none]"), ("mapping", "{a: 1}"),
                         ("number", "3"), ("quoted empty", '""')):
        e = level_is(f"unknown {label}", UNPROVEN + f"proof_level: {value}\n",
                     None, code=2)
        check(f"unknown {label}: refused and the raw text stays out",
              e.get("blocked") == "unknown_proof_level" and "banana" not in json.dumps(e), e)


def test_hook_refused_writes():
    e = level_is("refused waiver", "verdict: proven\nproof_level: none\n", "none", code=2)
    check("refused waiver carries blocked", e.get("blocked") == "proof_level_none_unbacked", e)
    e = level_is("refused level name",
                 "verdict: proven\nlevels:\n  banana:\n    status: pass\n", "full", code=2)
    check("refused level name carries blocked", e.get("blocked") == "unknown_level_name", e)


def refused_unreadable(name, content, want):
    """An unreadable file that is not `proven` or `needs-human` is refused."""
    e = level_is(name, content, want, code=2)
    check(f"{name}: tagged unreadable", e.get("blocked") == "unreadable_proof", e)


def test_hook_unreadable_yaml():
    bad = "broken: [\n"
    refused_unreadable("unreadable, no field", UNPROVEN + bad, "full")
    level_is("unreadable, proven, no field", "verdict: proven\n" + bad, "full")
    refused_unreadable("unreadable, full", UNPROVEN + "proof_level: Full # x\n" + bad, "full")
    refused_unreadable("unreadable, none", UNPROVEN + "proof_level: 'none'\n" + bad, "none")
    refused_unreadable("unreadable, null", UNPROVEN + "proof_level: null\n" + bad, "none")
    refused_unreadable("unreadable, capital null", UNPROVEN + "proof_level: Null\n" + bad, "none")
    refused_unreadable("unreadable, tilde", UNPROVEN + "proof_level: ~\n" + bad, "none")
    refused_unreadable("unreadable, empty", UNPROVEN + "proof_level:\n" + bad, "none")
    refused_unreadable("unreadable, repeated field: the last wins",
             UNPROVEN + "proof_level: none\nproof_level: full\n" + bad, "full")
    refused_unreadable("unreadable, odd form", UNPROVEN + "proof_level: [\n" + bad, None)
    level_is("unreadable, unknown word", UNPROVEN + "proof_level: banana\n" + bad,
             None, code=2)
    level_is("unreadable, refused waiver", "verdict: proven\nproof_level: none\n" + bad,
             "none", code=2)


def test_hook_emits_proof_verdict_in_one_place():
    source = HOOK.read_text(encoding="utf-8")
    check("every proof_verdict goes through the helper that adds the level",
          source.count('_t_emit("proof_verdict"') == 1,
          source.count('_t_emit("proof_verdict"'))


# ── the waiver command ──────────────────────────────────────────────────────

def waivable(tmp, *paths):
    root, base = new_repo(tmp)
    queue(root, "q", base)
    commit(root, *(paths or ("docs/x.md",)))
    return root


def proof_level(root, tele, *args):
    return subprocess.run([sys.executable, str(CEPA_QUEUE), "proof-level", "CS-1",
                           "--repo", str(root), *args],
                          capture_output=True, text=True, env=env_with(tele), timeout=60)


def test_write_leaves_one_event():
    with tempfile.TemporaryDirectory() as tmp:
        root = waivable(tmp)
        tele = Path(tmp) / "tele"
        r = proof_level(root, tele, "--write")
        events = events_of(tele)
    check("--write on none: exit 0 and `none`", r.returncode == 0 and r.stdout == "none\n",
          f"rc={r.returncode} {r.stdout!r} {r.stderr[-400:]!r}")
    got = [{k: v for k, v in e.items() if k != "ts"} for e in events]
    check("--write on none: exactly one event",
          got == [{"event": "proof_verdict", "repo": "repo", "card": "CS-1",
                   "verdict": "proven", "level": "none"}], events)


def test_event_names_the_repo_of_the_tree():
    """Run from elsewhere, with --repo: the event is of the item's repo."""
    with tempfile.TemporaryDirectory() as tmp:
        root = waivable(tmp)
        tele = Path(tmp) / "tele"
        r = subprocess.run([sys.executable, str(CEPA_QUEUE), "proof-level", "CS-1",
                            "--repo", str(root), "--write"], cwd=tmp,
                           capture_output=True, text=True, env=env_with(tele), timeout=60)
        events = events_of(tele)
    check("event repo is the item's, not the caller's directory",
          r.returncode == 0 and [e.get("repo") for e in events] == ["repo"], events)


def silent(name, code, paths=(), args=("--write",), block=False):
    with tempfile.TemporaryDirectory() as tmp:
        root = waivable(tmp, *paths)
        tele = Path(tmp) / "tele"
        if block:  # no docs/proof/ can be created in a read-only docs/
            (root / "docs").chmod(0o555)
        r = proof_level(root, tele, *args)
        events = events_of(tele)
        if block:
            (root / "docs").chmod(0o755)
    check(f"{name}: exit {code}", r.returncode == code,
          f"rc={r.returncode} {r.stdout!r} {r.stderr[-400:]!r}")
    check(f"{name}: no event", events == [], events)


def test_no_event_without_a_waiver_file():
    silent("without --write", 0, args=())
    silent("--json without --write", 0, args=("--json",))
    silent("--write on full", 3, paths=("common/lib/x.py",))
    silent("failed write", 4, block=True)


def test_unwritable_telemetry_changes_nothing():
    def once(tele_is_a_file):
        with tempfile.TemporaryDirectory() as tmp:
            root = waivable(tmp)
            tele = Path(tmp) / "tele"
            if tele_is_a_file:
                tele.write_text("x")
            r = proof_level(root, tele, "--write", "--json")
            proof = root / "docs" / "proof" / "CS-1.yaml"
            kept = [ln for ln in proof.read_text().splitlines()
                    if not ln.startswith(("reviewed_at", "base_commit", "head_commit"))] \
                if proof.is_file() else None
            return r.returncode, r.stdout, r.stderr, kept

    good, broken = once(False), once(True)
    check("unwritable telemetry: same exit code, output and file",
          good == broken and good[0] == 0 and good[3], f"{good} != {broken}")


# ── cepa metrics ────────────────────────────────────────────────────────────

def ev(level=None, repo="r", **extra):
    event = {"event": "proof_verdict", "repo": repo, "card": "A", "verdict": "proven",
             **extra}
    if level is not None:
        event["level"] = level
    return event


def fixture():
    """The ledger of CS-10."""
    return [ev("none"), ev("none"), ev("full"), ev()]


def report(events, *args):
    with tempfile.TemporaryDirectory() as tmp:
        write_ledger(tmp, events)
        r = metrics(tmp, *args)
    check("cepa-metrics exits 0", r.returncode == 0, r.stderr[-600:])
    return r.stdout


def body_of(out):
    return [ln.strip() for ln in section(out, TITLE) or []]


def counts(out):
    return [ln for ln in body_of(out)
            if ln.endswith(":") and len(ln.split()) == 1
            or len(ln.split()) == 2 and ln.split()[1].isdigit()]


def test_metrics_fixture():
    out = report(fixture())
    check("text: none 2, full 1, unrecorded 1",
          counts(out) == ["r:", "none 2", "full 1", "unrecorded 1"], out[-1500:])
    note = " ".join(body_of(out))
    for part in ("memória de cálculo", "conta-se EVENTOS proof_verdict, não itens",
                 "(campo blocked) não conta", "sem o campo level",
                 "diferente de `none` e `full`", "`unrecorded`"):
        check(f"calculation note says: {part}", part in note, note)


def test_metrics_json():
    data = json.loads(report(fixture(), "--json"))
    check("json: proof_levels per repo",
          data.get("proof_levels") == {"r": {"none": 2, "full": 1, "unrecorded": 1}},
          data.get("proof_levels"))


def test_metrics_two_repos():
    events = [ev("full", repo="z"), ev("none", repo="b"), ev("none", repo="b"),
              ev("none", repo="")]
    out = report(events)
    check("one block per repo, in name order",
          counts(out) == ["?:", "none 1", "b:", "none 2", "z:", "full 1"], counts(out))
    data = json.loads(report(events, "--json"))
    check("json: two repos do not mix",
          data.get("proof_levels") == {"?": {"none": 1}, "b": {"none": 2},
                                       "z": {"full": 1}}, data.get("proof_levels"))
    check("--repo filters", counts(report(events, "--repo", "z")) == ["z:", "full 1"])


def test_metrics_blocked_and_bad_values():
    events = [ev("none", blocked="proof_level_none_unbacked"), ev("full"),
              ev("banana"), ev(["none"]), ev("none", blocked=""),
              {"event": "other", "repo": "r", "level": "none"}]
    out = report(events)
    check("blocked and other events excluded, bad values are unrecorded",
          counts(out) == ["r:", "unrecorded 2", "full 1", "none 1"], counts(out))


def test_metrics_empty():
    out = report([{"event": "session_start", "repo": "r"}])
    check("the section prints even when empty", "(nenhum)" in body_of(out), out[-1500:])
    data = json.loads(report([ev("none", blocked="x")], "--json"))
    check("json: nothing accepted, empty object", data.get("proof_levels") == {},
          data.get("proof_levels"))


def test_end_to_end():
    with tempfile.TemporaryDirectory() as tmp:
        root = waivable(tmp)
        tele = Path(tmp) / "tele"
        proof_level(root, tele, "--write")
        out = metrics(str(tele)).stdout
    check("command writes the waiver, metrics shows `none 1`",
          counts(out) == ["repo:", "none 1"], out[-1500:])


def main():
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn) and fn.__module__ == __name__:
            fn()
    if FAILURES:
        print(f"\n{len(FAILURES)} falha(s): {', '.join(FAILURES)}")
        return 1
    print("\ntudo verde")
    return 0


if __name__ == "__main__":
    sys.exit(main())
