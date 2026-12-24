#!/usr/bin/env python3
"""Tests for the proof bounce section of `cepa-metrics` (CS-11 of
docs/spec/unproven-reasons-reach-the-builder.md).

Per repo: bounced items ÷ proven items, with the arithmetic in the line, and the
number of bounce rounds. Counted per ITEM (`card`), not per event. Proven item:
at least one `proof_verdict` in the window; bounced item: at least one
`unproven`; round: an `unproven` whose previous verdict of the same item was not
`unproven`. An event with `blocked` is a write the hook refused and never counts.

CS-12 adds a second block: per repo, how many times each reason of an `unproven` verdict
was recorded, over events (not items); an `unproven` without a usable reason is
`unrecorded`.

The ledger is a throwaway directory (CEPA_TELEMETRY_DIR); the expected values
were counted by hand over it.

CS-13: `--json` carries the same numbers, per repo, under `proof_bounces`.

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
REASONS_TITLE = "motivos de `unproven`"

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


def section(out, title=TITLE):
    """The lines of the section with `title`, or None when the report has none."""
    lines = out.splitlines()
    for i, ln in enumerate(lines):
        if ln.startswith("## ") and title in ln:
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


def unproven(*reasons, repo="r", **extra):
    """One `unproven` event; without arguments it has no `reasons` field."""
    event = {**verdicts("A", "unproven", repo=repo)[0], **extra}
    if reasons:
        event["reasons"] = list(reasons)
    return event


def reason_counts(out):
    """The `name count` lines of the reasons section, in printed order."""
    body = section(out, REASONS_TITLE) or []
    return [ln.strip() for ln in body
            if len(ln.split()) == 2 and ln.split()[1].isdigit()]


def test_unproven_reasons_are_counted():
    """The declared red test of CS-12."""
    out = report([unproven("surviving-perturbation"),
                  unproven("surviving-perturbation", "vacuous-test"),
                  unproven()])
    for part in ("surviving-perturbation 2", "vacuous-test 1", "unrecorded 1"):
        check(f"output contains: {part}", part in out, out[-1500:])
    check("reasons: most frequent first, ties by name",
          reason_counts(out) == ["surviving-perturbation 2", "unrecorded 1",
                                 "vacuous-test 1"], str(reason_counts(out)))
    note = " ".join(ln.strip() for ln in section(out, REASONS_TITLE) or [])
    for part in ("memória de cálculo", "conta-se EVENTOS", "`unrecorded`",
                 "cada motivo do campo reasons soma 1",
                 "a soma pode passar do número de eventos",
                 "Motivo repetido no mesmo evento conta uma vez",
                 "(campo blocked) não conta"):
        check(f"reasons note says: {part}", part in note, note)


def test_unusable_reasons_are_unrecorded():
    """Empty list, non-list, and a list without a non-empty string."""
    base = verdicts("A", "unproven")[0]
    events = [{**base, "reasons": v} for v in
              ([], "vacuous-test", None, {"a": 1}, ["", 3, {"a": 1}])]
    out = report(events)
    check("unusable reasons: unrecorded 5", reason_counts(out) == ["unrecorded 5"],
          str(reason_counts(out)) + out[-800:])
    out = report([{**base, "reasons": ["vacuous-test", 3]}])
    check("a bad entry beside a good one is dropped",
          reason_counts(out) == ["vacuous-test 1"], str(reason_counts(out)))


def test_reasons_count_only_accepted_unproven():
    """A refused write and other verdicts add nothing; an event without card
    still has reasons; --repo filters."""
    events = [unproven("kept"), unproven("refused", blocked="unknown_status"),
              {**verdicts("A", "proven")[0], "reasons": ["other-verdict"]},
              unproven("kept", card=""), unproven("elsewhere", repo="other"),
              {"event": "other", "repo": "r", "verdict": "unproven",
               "reasons": ["other-event"]}]
    out = report(events, "--repo", "r")
    check("only accepted unproven of the repo, card or not",
          reason_counts(out) == ["kept 2"], str(reason_counts(out)))


def test_empty_blocked_still_counts_the_reasons():
    """Only a `blocked` with a value is a refused write."""
    out = report([unproven("vacuous-test", blocked="")])
    check("empty blocked: the reason is counted",
          reason_counts(out) == ["vacuous-test 1"], str(reason_counts(out)))


def test_reasons_are_per_repo():
    """The same reason in two repos is two counts; no repo name goes to `?`."""
    out = report([unproven("a-reason", repo="z"), unproven("a-reason", repo="b"),
                  unproven("a-reason", repo="b"), unproven("a-reason", repo="")])
    body = [ln.strip() for ln in section(out, REASONS_TITLE) or []]
    check("one block per repo, in name order",
          body[:6] == ["?:", "a-reason 1", "b:", "a-reason 2", "z:", "a-reason 1"],
          str(body))


def test_frequency_beats_name():
    """The most frequent reason comes first even when its name sorts last."""
    out = report([unproven("a-rare"), unproven("z-common"), unproven("z-common")])
    check("most frequent reason first", reason_counts(out) == ["z-common 2", "a-rare 1"],
          str(reason_counts(out)))


def test_repeated_reason_counts_once_per_event():
    out = report([unproven("vacuous-test", "vacuous-test", "surviving-perturbation")])
    check("a reason repeated in one event counts once",
          reason_counts(out) == ["surviving-perturbation 1", "vacuous-test 1"],
          str(reason_counts(out)))


def test_no_unproven_events():
    out = report(verdicts("A", "proven"))
    body = section(out, REASONS_TITLE)
    check("without unproven the reasons section says there is none",
          body is not None and any(ln.strip() == "(nenhum)" for ln in body), out[-1500:])


def cs12_events():
    """The three events of the declared red test of CS-12."""
    return [unproven("surviving-perturbation"),
            unproven("surviving-perturbation", "vacuous-test"),
            unproven()]


def json_report(events, *args):
    """The whole `--json` dump, parsed."""
    out = report(events, "--json", *args)
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        check("--json output parses as a whole", False, out[-800:])
        return {}


def test_json_has_the_same_numbers():
    """The declared red test of CS-13. The events of CS-12 go in without card, so
    the CS-11 numbers stay 3 / 2 / 3; the four `unproven` of the CS-11 fixture
    have no `reasons` and add to `unrecorded`."""
    events = fixture() + [{**e, "card": ""} for e in cs12_events()]
    data = json_report(events, "--repo", "r")
    check("json: proof_bounces of the two fixtures",
          data.get("proof_bounces") == {"r": {
              "proven_items": 3, "bounced_items": 2, "bounce_rounds": 3,
              "events_without_card": 3,
              "unproven_reasons": {"surviving-perturbation": 2, "vacuous-test": 1,
                                   "unrecorded": 4 + 1}}},
          str(data.get("proof_bounces")))
    old = {"period", "total_events", "by_event", "sessions_per_repo", "builds",
           "gate_blocks", "gate_warns", "proof_verdicts", "proof_blocks",
           "report_style", "atrito", "tokens", "mode_menu", "custom_events"}
    check("json keeps the old keys", old <= set(data), str(sorted(data)))


def test_json_repos_do_not_mix():
    """`q` has only a card-less unproven: reasons and no item. `s` was never
    bounced: items and no reason."""
    events = (verdicts("A", "unproven", "proven") + verdicts("A", "proven", repo="s")
              + [unproven("vacuous-test", repo="q", card="")])
    data = json_report(events).get("proof_bounces")
    check("json: one object per repo, zeros and empty map for the missing part",
          data == {
              "r": {"proven_items": 1, "bounced_items": 1, "bounce_rounds": 1,
                    "events_without_card": 0, "unproven_reasons": {"unrecorded": 1}},
              "s": {"proven_items": 1, "bounced_items": 0, "bounce_rounds": 0,
                    "events_without_card": 0, "unproven_reasons": {}},
              "q": {"proven_items": 0, "bounced_items": 0, "bounce_rounds": 0,
                    "events_without_card": 1,
                    "unproven_reasons": {"vacuous-test": 1}}},
          str(data))


def test_json_leaves_blocked_writes_out():
    events = verdicts("A", "proven") + [unproven("refused", blocked="unknown_status")]
    data = json_report(events).get("proof_bounces")
    check("json: a blocked event adds no round and no reason",
          data == {"r": {"proven_items": 1, "bounced_items": 0, "bounce_rounds": 0,
                         "events_without_card": 0, "unproven_reasons": {}}},
          str(data))


def test_json_without_verdicts_is_empty():
    data = json_report([{"event": "session_start", "repo": "r"}])
    check("json: no proof_verdict gives an empty object",
          data.get("proof_bounces") == {}, str(data.get("proof_bounces")))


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
               test_repos_are_ordered_by_proven_then_name,
               test_unproven_reasons_are_counted, test_unusable_reasons_are_unrecorded,
               test_reasons_count_only_accepted_unproven,
               test_empty_blocked_still_counts_the_reasons, test_reasons_are_per_repo,
               test_frequency_beats_name, test_repeated_reason_counts_once_per_event,
               test_no_unproven_events, test_json_has_the_same_numbers,
               test_json_repos_do_not_mix, test_json_leaves_blocked_writes_out,
               test_json_without_verdicts_is_empty):
        fn()
    if FAILURES:
        print(f"\n{len(FAILURES)} falha(s): {', '.join(FAILURES)}")
        return 1
    print("\ntudo verde")
    return 0


if __name__ == "__main__":
    sys.exit(main())
