#!/usr/bin/env python3
"""`proof-verdict-guard` keeps a copy of every proof file it refuses
(queue item v-next-keep-refused-proof).

A refused Write never reaches disk, so the hook's stdin payload is the only place
the content exists. The copy goes to `<telemetry dir>/refused-proofs/`, and the
telemetry event names it in `refused_file` (null when saving failed). A failed
save changes neither the exit code nor the message.
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from _isolated_telemetry import isolate

isolate()
TMP = Path(tempfile.mkdtemp(prefix="proof-refused-kept-")).resolve()
TELE = TMP / "tele"
KEPT = TELE / "refused-proofs"
ROOT = TMP / "repo"
(ROOT / "docs" / "proof").mkdir(parents=True)

REPO = Path(__file__).resolve().parent.parent
HOOK = REPO / "build-hex" / "hooks" / "proof-verdict-guard.py"
FAILURES = []


def check(name, cond, detail=""):
    print(f"  ok  {name}" if cond else f"FAIL  {name}  {detail}")
    if not cond:
        FAILURES.append(name)


def fresh():
    if TELE.is_file():
        TELE.unlink()
    shutil.rmtree(TELE, ignore_errors=True)


def run(content, stem="CS-1", tele=TELE, env_over=None):
    payload = json.dumps({
        "tool_name": "Write", "cwd": str(ROOT),
        "tool_input": {"file_path": str(ROOT / "docs" / "proof" / f"{stem}.yaml"),
                       "content": content}})
    env = dict(os.environ, **(env_over or {}))
    if tele is None:
        env.pop("CEPA_TELEMETRY_DIR", None)
    else:
        env["CEPA_TELEMETRY_DIR"] = str(tele)
    return subprocess.run([sys.executable, str(HOOK)], input=payload, env=env,
                          capture_output=True, text=True, cwd=str(TMP))


def ledger(tele=TELE):
    return [json.loads(line) for f in sorted(tele.glob("events-*.jsonl"))
            for line in f.read_text(encoding="utf-8").splitlines()]


def kept():
    return sorted(KEPT.glob("*")) if KEPT.is_dir() else []


def proof(verdict="proven", head="", levels="  l2_coverage:\n    status: pass\n"):
    return f"card: CS-1\nverdict: {verdict}\n{head}levels:\n{levels}"


PERT_SKIPPED = ("  l3_load_bearing:\n    perturbation:\n"
                "      status: skipped\n")
# name: (content, event, `blocked` tag)
REFUSALS = {
    "proven+skipped": (proof(levels=PERT_SKIPPED), "proof_block", None),
    "level name": (proof(levels="  l2_external_coverage:\n    status: pass\n"),
                   "proof_verdict", "unknown_level_name"),
    "l2": (proof("needs-human",
                 levels="  l2_coverage:\n    status: waived\n"),
           "proof_verdict", "l2_waived_unbacked"),
    "l4": (proof("needs-human",
                 levels="  l4_adversarial_input:\n    status: waived\n"),
           "proof_verdict", "l4_waived_unbacked"),
    "proof_level": (proof(head="proof_level: partial\n"),
                    "proof_verdict", "unknown_proof_level"),
    "no reasons": (proof("unproven"), "proof_verdict", "unproven_without_reasons"),
    "unreadable": ("card: [\nverdict: unproven\n", "proof_verdict",
                   "unreadable_proof"),
    "status": (proof(levels="  l2_coverage:\n    status: banana\n"),
               "proof_verdict", "unknown_status"),
}

REL = re.compile(r"refused-proofs/CS-1\.\d{8}T\d{12}Z-\d+\.yaml")


def refused(name, r, content, event, tag, pattern=REL):
    """Exit 2, one copy with the exact bytes, one event that points to it."""
    check(f"{name}: refused", r.returncode == 2, f"rc={r.returncode} {r.stderr[-600:]!r}")
    events = ledger()
    check(f"{name}: one event", [(e["event"], e.get("blocked")) for e in events]
          == [(event, tag)], events)
    files = kept()
    check(f"{name}: one copy", len(files) == 1, files)
    if len(files) != 1 or len(events) != 1:
        return
    check(f"{name}: same bytes",
          files[0].read_bytes() == content.encode("utf-8", "surrogatepass"),
          files[0].read_bytes()[:200])
    rel = events[0].get("refused_file")
    check(f"{name}: event points to the copy",
          rel == f"refused-proofs/{files[0].name}", rel)
    check(f"{name}: relative name", bool(pattern.fullmatch(rel or "")), rel)
    check(f"{name}: message does not mention the copy",
          "refused-proofs" not in r.stderr and "refused_file" not in r.stderr,
          r.stderr[-600:])


# ── every refusal keeps its file ─────────────────────────────────────────────
for name, (content, event, tag) in REFUSALS.items():
    fresh()
    refused(name, run(content), content, event, tag)

# the name carries the UTC time of the refusal
fresh()
before = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
run(REFUSALS["status"][0])
after = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
stamps = [f.name.split(".")[1].split("-")[0] for f in kept()]
check("name: UTC timestamp", len(stamps) == 1 and before <= stamps[0] <= after,
      (before, stamps, after))

# ── nothing is lost afterwards ───────────────────────────────────────────────
fresh()
first = REFUSALS["proven+skipped"][0]
run(first)
copy = kept()
r = run(proof("needs-human", levels=PERT_SKIPPED))
check("rewrite: accepted", r.returncode == 0, r.stderr)
check("rewrite: refused copy intact",
      kept() == copy and len(copy) == 1 and copy[0].read_bytes() == first.encode(),
      kept())
check("rewrite: accepted event has no refused_file",
      "refused_file" not in ledger()[-1], ledger()[-1])

fresh()
second = first + "# again\n"
run(first)
run(second)
check("two refusals: two files", sorted(f.read_bytes() for f in kept())
      == sorted([first.encode(), second.encode()]), kept())
check("two refusals: two names",
      len({e.get("refused_file") for e in ledger()}) == 2, ledger())

# ── accepted writes save nothing ─────────────────────────────────────────────
for name, content in (
        ("proven", proof()),
        ("unproven", proof("unproven", head="unproven_reasons: [vacuous-test]\n")),
        ("needs-human", proof("needs-human"))):
    fresh()
    r = run(content)
    check(f"accepted {name}: exit 0", r.returncode == 0, r.stderr)
    check(f"accepted {name}: nothing saved", not KEPT.exists(), kept())
    check(f"accepted {name}: event without refused_file",
          len(ledger()) == 1 and "refused_file" not in ledger()[0], ledger())

# ── a failed save changes nothing about the refusal ──────────────────────────
for name in ("proven+skipped", "status"):
    content = REFUSALS[name][0]
    fresh()
    good = run(content)
    fresh()
    TELE.mkdir()
    KEPT.write_text("not a folder")
    r = run(content)
    check(f"unwritable {name}: same exit and stderr",
          (r.returncode, r.stderr) == (2, good.stderr), (r.returncode, r.stderr[-600:]))
    events = ledger()
    check(f"unwritable {name}: refused_file is null",
          len(events) == 1 and "refused_file" in events[0]
          and events[0]["refused_file"] is None, events)

# the whole telemetry dir unusable: still the same refusal
fresh()
good = run(first)
fresh()
TELE.write_text("not a folder")
r = run(first)
check("unwritable telemetry dir: same exit and stderr",
      (r.returncode, r.stderr) == (2, good.stderr), (r.returncode, r.stderr[-600:]))

# ── where it goes without CEPA_TELEMETRY_DIR ─────────────────────────────────
home = TMP / "home"
r = run(first, tele=None, env_over={"HOME": str(home)})
default = home / ".claude" / "cepa-telemetry"
check("default dir: copy under ~/.claude/cepa-telemetry",
      r.returncode == 2 and [f.read_bytes() for f in
                             default.glob("refused-proofs/*.yaml")] == [first.encode()],
      list(default.rglob("*")))
# a telemetry dir that does not exist yet is created, parents included
deep = TMP / "not" / "there" / "yet"
run(first, tele=deep)
check("missing telemetry dir: created", len(list(deep.glob("refused-proofs/*"))) == 1,
      list(deep.rglob("*")))

# ── bytes as written ─────────────────────────────────────────────────────────
base = REFUSALS["status"][0]
for name, content in (
        ("CRLF", base.replace("\n", "\r\n")),
        ("non-ASCII", base + "# não há prova: 測試 ✓\n"),
        ("lone surrogate", base + "note: \ud800 \udcff\n"),
        ("no final newline", base.rstrip("\n"))):
    fresh()
    r = run(content)
    files = kept()
    check(f"{name}: refused and kept byte for byte",
          r.returncode == 2 and len(files) == 1
          and files[0].read_bytes() == content.encode("utf-8", "surrogatepass"),
          (r.returncode, r.stderr[-400:], [f.read_bytes()[-60:] for f in files]))

# ── a very long stem is cut so the name fits ─────────────────────────────────
for name, stem in (("ascii", "A" * 300), ("multibyte", "é測" * 120),
                   # the 150-byte cut falls inside a character
                   ("split", "a" + "é測" * 120)):
    fresh()
    r = run(first, stem=stem)
    files = kept()
    check(f"long {name} stem: refused and kept",
          r.returncode == 2 and len(files) == 1
          and files[0].read_bytes() == first.encode(), (r.returncode, files))
    if files:
        cut = files[0].name.split(".")[0]
        check(f"long {name} stem: the name starts with the cut stem",
              len(cut) >= 50 and stem.startswith(cut)
              and len(files[0].name.encode()) <= 255, files[0].name)

# ── odd stems: the refusal stands ────────────────────────────────────────────
fresh()
r = run(first, stem="a\ud800")
check("surrogate stem: refused and content kept",
      r.returncode == 2 and [f.read_bytes() for f in kept()] == [first.encode()],
      (r.returncode, r.stderr[-400:], kept()))

# no file can be named with a NUL byte, so a copy may or may not be kept
fresh()
good = run(first)
fresh()
r = run(first, stem="a\0b")
check("NUL stem: same exit and refusal message",
      (r.returncode, r.stderr) == (2, good.stderr.replace("CS-1", "a\0b")),
      (r.returncode, r.stderr[-600:]))

# ── never overwrite: same clock, same process ────────────────────────────────
spec = importlib.util.spec_from_file_location("guard", HOOK)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


class Frozen(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 12, 30, 20, 0, 0, 123456, tzinfo=tz)


fresh()
keep = getattr(guard, "keep_refused", None)
check("exclusive: keep_refused exists", keep is not None)
if keep:
    guard.datetime = Frozen
    os.environ["CEPA_TELEMETRY_DIR"] = str(TELE)
    one = keep("CS-1", "first")
    two = keep("CS-1", "second")
    check("exclusive: the name", one ==
          f"refused-proofs/CS-1.20261230T200000123456Z-{os.getpid()}.yaml", one)
    check("exclusive: the second save fails, the first copy stays",
          two is None and [f.read_text() for f in kept()] == ["first"],
          (two, [f.read_text() for f in kept()]))

shutil.rmtree(TMP, ignore_errors=True)
if FAILURES:
    print(f"\n{len(FAILURES)} FAILURE(S)")
    sys.exit(1)
print("\nOK")
