#!/usr/bin/env python3
"""Tests for the proof bounce section of `cepa-metrics` (CS-11 of
docs/spec/unproven-reasons-reach-the-builder.md).

Per repo: bounced items ÷ proven items, with the arithmetic in the line, and the
number of bounce rounds. Counted per ITEM (`card`), not per event. Proven item:
at least one `proof_verdict` in the window; bounced item: at least one
`unproven`; round: an `unproven` whose previous verdict of the same item was not
`unproven`. An event with `blocked` is a write the hook refused and never counts.

The ledger is a throwaway directory (CEPA_TELEMETRY_DIR); the expected values
were counted by hand over it.

Run: tests/run-all.sh --quick test_cepa_metrics_proof_bounces
"""

import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
METRICS = REPO / "common" / "bin" / "cepa-metrics"
TITLE = "itens devolvidos"

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}   {detail}")
        FAILURES.append(name)


def verdicts(card, *names, repo="r"):
    return [{"event": "proof_verdict", "repo": repo, "card": card, "verdict": v}
            for v in names]


def fixture():
    """The ledger of CS-11: A bounced once (two writes), B never, C twice."""
    return (verdicts("A", "unproven", "unproven", "proven")
            + verdicts("B", "proven")
            + verdicts("C", "unproven", "needs-human", "unproven", "proven"))


def write_ledger(tmp, events, file_order=None):
    """Timestamps follow the order of `events`; `file_order` changes only the
    order of the lines in the file."""
    base = datetime.now(timezone.utc) - timedelta(days=1)
    lines = [json.dumps({"ts": (base + timedelta(minutes=i)).isoformat(), **e})
             for i, e in enumerate(events)]
    if file_order:
        lines = file_order(lines)
    (Path(tmp) / f"events-{base.strftime('%Y-%m')}.jsonl").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")


def run(tmp, *args):
    env = {**os.environ, "CEPA_TELEMETRY_DIR": tmp}
    return subprocess.run([sys.executable, str(METRICS), *args], capture_output=True,
                          text=True, env=env, timeout=60)


def section(out):
    """The lines of the bounce section, or None when the report has none."""
    lines = out.splitlines()
    for i, ln in enumerate(lines):
        if ln.startswith("## ") and TITLE in ln:
            body = []
            for nxt in lines[i + 1:]:
                if nxt.startswith("## "):
                    break
                body.append(nxt)
            return body
    return None


def report(events, *args, file_order=None):
    with tempfile.TemporaryDirectory() as tmp:
        write_ledger(tmp, events, file_order)
        r = run(tmp, *args)
    check("cepa-metrics exits 0", r.returncode == 0, r.stderr[-600:])
    return r.stdout


def repo_line(out, repo):
    found = [ln for ln in (section(out) or []) if ln.strip().startswith(f"{repo}:") and "÷" in ln]
    return found[0] if len(found) == 1 else ""


def test_bounced_items_and_rounds():
    """The declared red test."""
    out = report(fixture(), "--repo", "r")
    body = section(out)
    check("the report has a bounce section", body is not None, out[-1500:])
    line = repo_line(out, "r")
    check("2 ÷ 3 = 67% bounced items", "2 ÷ 3 = 67%" in line, line)
    check("3 bounce rounds", "3 rodada(s) de devolução" in line, line)
    check("the section explains the calculation",
          any("memória de cálculo" in ln for ln in body or []), "\n".join(body or []))
    note = " ".join(ln.strip() for ln in body or [])
    for part in ("conta-se ITENS (campo card), não eventos", "devolvidos ÷ provados × 100",
                 "provado = item com ao menos um veredito",
                 "devolvido = ao menos um `unproven`", "rodada = um `unproven` cujo",
                 "veredito anterior do mesmo item", "(campo blocked) não conta"):
        check(f"calculation note says: {part}", part in note, note)
    check("the ratio line says what is divided",
          "2 ÷ 3 = 67% de itens devolvidos (2 devolvido(s) de 3 provado(s))" in line, line)
    check("no card-less event, no card-less note",
          body is not None and not any("sem card" in ln for ln in body),
          "\n".join(body or []))


def test_other_repo_does_not_mix():
    """Same card name in another repo is another item, and its `proven` between
    two `unproven` of repo r does not open a round there."""
    events = (verdicts("A", "unproven") + verdicts("A", "proven", repo="other")
              + verdicts("A", "unproven") + verdicts("B", "proven"))
    out = report(events)
    check("repo r: 1 ÷ 2 = 50%, 1 round",
          "1 ÷ 2 = 50%" in repo_line(out, "r")
          and "1 rodada(s)" in repo_line(out, "r"), out[-1500:])
    check("repo other: 0 ÷ 1 = 0%, 0 rounds",
          "0 ÷ 1 = 0%" in repo_line(out, "other")
          and "0 rodada(s)" in repo_line(out, "other"), out[-1500:])
    check("--repo other leaves r out", repo_line(report(events, "--repo", "other"), "r") == "")


def test_blocked_writes_do_not_count():
    """A refused write is no verdict: a blocked-only item is not proven, a
    blocked `unproven` is no bounce, and a blocked `proven` between two
    `unproven` does not open a second round."""
    def refused(card, verdict):
        return [{**verdicts(card, verdict)[0], "blocked": "unknown_status"}]

    events = (verdicts("A", "unproven") + refused("A", "proven") + verdicts("A", "unproven")
              + verdicts("B", "proven") + refused("B", "unproven")
              + refused("C", "unproven"))
    line = repo_line(report(events), "r")
    check("blocked events: 1 ÷ 2 = 50%", "1 ÷ 2 = 50%" in line, line)
    check("blocked events: 1 round", "1 rodada(s)" in line, line)


def test_order_is_by_timestamp_not_by_file():
    """By time: unproven, proven, unproven = 2 rounds. The file holds the lines
    as unproven, unproven, proven, which read in file order would give 1."""
    out = report(verdicts("A", "unproven", "proven", "unproven"),
                 file_order=lambda ls: [ls[0], ls[2], ls[1]])
    line = repo_line(out, "r")
    check("rounds follow the timestamp", "2 rodada(s)" in line, line)


def test_no_proof_verdict_events():
    out = report([{"event": "session_start", "repo": "r"}])
    body = section(out)
    check("without verdicts the section says there is none",
          body is not None and any(ln.strip() == "(nenhum)" for ln in body), out[-1500:])
    check("without verdicts no division is printed",
          not any("÷" in ln for ln in body or []), "\n".join(body or []))


def test_event_without_card_is_reported_apart():
    """Without a card there is no item to attribute the verdict to."""
    events = verdicts("A", "proven") + [
        {"event": "proof_verdict", "repo": "r", "verdict": "unproven"}]
    out = report(events)
    check("card-less event stays out of the count",
          "0 ÷ 1 = 0%" in repo_line(out, "r"), out[-1500:])
    check("card-less event is mentioned",
          any("1 evento(s) proof_verdict sem card" in ln for ln in section(out) or []),
          out[-1500:])


def test_repo_with_only_card_less_events():
    """No item to divide by: the note is printed and no division."""
    out = report([{"event": "proof_verdict", "repo": "r", "verdict": "unproven"}])
    body = section(out) or []
    check("only card-less events: note printed, no ratio line",
          any("sem card" in ln for ln in body) and repo_line(out, "r") == "",
          out[-1500:])
    check("only card-less events: the section does not say there is none",
          not any(ln.strip() == "(nenhum)" for ln in body), out[-1500:])


def test_card_less_note_counts_events_not_items():
    """One proven item and two card-less events: the note says 2, not 1. An
    empty card is no item either."""
    events = verdicts("A", "proven") + verdicts("", "unproven") + [
        {"event": "proof_verdict", "repo": "r", "verdict": "unproven"}]
    out = report(events)
    check("two card-less events are counted as two, out of the count",
          any("r: 2 evento(s) proof_verdict sem card, fora da conta" in ln
              for ln in section(out) or []), out[-1500:])
    check("empty card is no item", "0 ÷ 1 = 0%" in repo_line(out, "r"), out[-1500:])


def test_event_without_repo_goes_to_question_mark():
    """The telemetry writer may fail to name the repo: absent or empty, the
    verdicts are reported under `?`."""
    nameless = [{"event": "proof_verdict", "card": "A", "verdict": "proven"}]
    for label, events in (("absent", nameless), ("empty", verdicts("A", "proven", repo=""))):
        out = report(events + verdicts("B", "proven"))
        check(f"repo {label}: reported as ?", "0 ÷ 1 = 0%" in repo_line(out, "?"),
              out[-1500:])


def test_empty_blocked_is_not_a_refusal():
    """Only a `blocked` with a reason is a refused write."""
    out = report([{**verdicts("A", "unproven")[0], "blocked": ""}])
    line = repo_line(out, "r")
    check("empty blocked counts: 1 ÷ 1 = 100%", "1 ÷ 1 = 100%" in line, out[-1500:])


def test_event_without_verdict_still_proves_the_item():
    """"Proven" is any verdict line of the item, even one with no verdict value."""
    out = report([{"event": "proof_verdict", "repo": "r", "card": "A"}]
                 + verdicts("B", "unproven") + verdicts("C", "proven"))
    line = repo_line(out, "r")
    check("no verdict value: 1 ÷ 3 = 33%", "1 ÷ 3 = 33%" in line, out[-1500:])


def test_needs_human_alone_is_no_bounce():
    """D got only `needs-human` before `proven`: it is proven, but it was not
    bounced and opened no round."""
    events = fixture() + verdicts("D", "needs-human", "proven")
    line = repo_line(report(events, "--repo", "r"), "r")
    check("needs-human only: 2 ÷ 4 = 50%", "2 ÷ 4 = 50%" in line, line)
    check("needs-human only: 3 rounds", "3 rodada(s)" in line, line)
    check("needs-human only: parenthetical counts",
          "(2 devolvido(s) de 4 provado(s))" in line, line)


def test_repos_are_ordered_by_proven_then_name():
    """z has more proven items and comes first despite its name; a and b tie and
    come in name order, although b appears first in the ledger."""
    events = (verdicts("A", "proven", repo="b") + verdicts("A", "proven", repo="a")
              + verdicts("A", "proven", repo="z") + verdicts("B", "proven", repo="z"))
    body = section(report(events)) or []
    order = [ln.strip().split(":")[0] for ln in body if "÷" in ln and "provado(s))" in ln]
    check("repos: most proven first, ties by name", order == ["z", "a", "b"], str(order))


def main():
    for fn in (test_bounced_items_and_rounds, test_other_repo_does_not_mix,
               test_blocked_writes_do_not_count, test_order_is_by_timestamp_not_by_file,
               test_no_proof_verdict_events, test_event_without_card_is_reported_apart,
               test_repo_with_only_card_less_events,
               test_card_less_note_counts_events_not_items,
               test_event_without_repo_goes_to_question_mark,
               test_empty_blocked_is_not_a_refusal,
               test_event_without_verdict_still_proves_the_item,
               test_needs_human_alone_is_no_bounce,
               test_repos_are_ordered_by_proven_then_name):
        fn()
    if FAILURES:
        print(f"\n{len(FAILURES)} falha(s): {', '.join(FAILURES)}")
        return 1
    print("\ntudo verde")
    return 0


if __name__ == "__main__":
    sys.exit(main())
