#!/usr/bin/env python3
"""The closing of `cepa run decide` says what the owner answered and what comes next
(feedback fb-20261209-2, BACKLOG "O fechamento do `cepa run decide` não mostra o que o
dono respondeu nem o que vem depois").

Origin (owner, 2026-12-09): after answering 14 questions the owner read only
`C3-x -> pending`. The closing did not repeat the answer, did not say which item holds a
held item, did not give the subject of what was left for later and brought no next command.

Against the real `cepa run decide`, on a pty, in a real git repo, one queue with:
  ya   waiting, answered yes   -> back to the queue, runnable
  nb   waiting, answered no    -> stays blocked, the question comes back
  lt   waiting, left for later (Enter)
  dep  pending, held by `lt`   -> "Not on you", must name `lt`

The closing brings, per answered item, the short question, the answer written out and its
effect; names what holds each "Not on you" item; gives the subject of each item left for
later; and ends with ONE command (the run of what became runnable; with nothing runnable,
the come-back command).
"""
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_cepa_until_all as al  # noqa: E402
from test_cepa_until import item, build_repo, CEPA_UNTIL  # noqa: E402
from test_cepa_until_decide import on_tty, items_of, load_module  # noqa: E402
from test_cepa_until import fake_claude  # noqa: E402
import test_cepa_until_decide as dec  # noqa: E402

FAILURES = []

ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
for v in ("CEPA_RUN", "CEPA_UNTIL_RUN", "CEPA_AUTONOMOUS_RUN_ID", "CLAUDE_AUTONOMOUS_RUN_ID",
          "COLUMNS", "LINES"):
    ENV.pop(v, None)

Q_YES = "O lote de faturamento já chegou?"
Q_NO = "O contrato foi assinado?"
Q_LATER = "A imagem de produção foi aprovada?"


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def flat(text):
    return " ".join(re.sub(r"\x1b\[[0-9;]*m", "", text).replace("│", " ").split())


def waiting(ident, question):
    it = item(ident, status="blocked")
    it["evidence"] = "espera algo de fora"
    it["owner_question"] = f"{question} Recomendo sim: sim"
    it["owner_summary"] = {"impede": "algo de fora ainda não aconteceu",
                           "se_sim": "o item volta à fila e pode rodar",
                           "se_nao": "o item fica parado"}
    return it


def queue_items():
    dep = item("dep")
    dep["blocked_by"] = ["lt"]
    return [waiting("ya", Q_YES), waiting("nb", Q_NO), waiting("lt", Q_LATER), dep]


def run_decide(root, plain=False):
    env = dict(ENV, CEPA_RUN_COLOR="never", TERM="dumb") if plain else ENV
    trigger = "[q] quit: " if plain else "[n] "
    inputs = [(trigger, "y"), ("Anything to add", ""),
              (trigger, "n"), ("Anything to add", ""),
              (trigger, "")]
    return on_tty([sys.executable, str(CEPA_UNTIL), "decide", "fila", "--repo", str(root)],
                  str(root), inputs=inputs, env=env, timeout=90)


def closing_of(out):
    text = flat(out)
    i = text.lower().rfind("answered now")
    j = text.lower().rfind("not on you")
    cut = min(x for x in (i, j) if x >= 0) if max(i, j) >= 0 else 0
    return text[cut:]


ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")


def command_lines(out):
    """Every line of the closing (from "answered now" / "Not on you" to the end) that
    holds a `cepa run` / `cepa-run` command, whatever its prefix. Two kinds of line are
    left out because they are not the closing's own next step: the `commit:` line (and
    the `commit <sha>:` line `cepa-queue answer` prints), a record of what was
    committed, and the `✓` line, which echoes the `cepa-queue answer` output and may
    mention `cepa run decide` as the place the kept question comes back."""
    return [l for l in closing_lines(out)
            if re.search(r"cepa[ -]run\b", l) and not l.startswith(("✓", "commit"))]


def last_command(closing):
    found = re.findall(r"cepa[ -]run (?:decide )?\S+(?: --for 2h)?", closing)
    return found[-1] if found else ""


def assert_closing(closing, root, label, cmds):
    check(f"{label}: both answers are written out, each with its question",
          f"asked: {Q_YES}" in closing and "answer: yes" in closing
          and f"asked: {Q_NO}" in closing and "answer: no" in closing, closing)
    check(f"{label}: each answer carries its effect",
          "effect: back to the queue" in closing
          and "effect: stays blocked" in closing, closing)
    check(f"{label}: the item left for later shows its subject",
          f"lt: {Q_LATER}" in closing or f"lt · {Q_LATER}" in closing, closing)
    check(f"{label}: the Not on you item names what holds it",
          re.search(r"dep \(.*held by lt\b", closing) is not None
          or re.search(r"dep \(.*waits for lt\b", closing) is not None, closing)
    cmd = last_command(closing)
    check(f"{label}: ends with the run of what became runnable, as the one last command",
          cmd == "cepa run fila --for 2h", closing[-400:])
    check(f"{label}: exactly ONE command line, the run",
          [c for c in cmds] == ["para rodar: cepa run fila --for 2h"], cmds)
    check(f"{label}: what was left says it stays open, with no command",
          "1 question left for later stays open; the run below brings it back at its end"
          in closing
          and 'your "no" is kept; the run below does not ask it again' in closing, closing)


def test_one_yes_one_no_one_later_styled():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, queue_items())
        rc, out = run_decide(root)
        closing = closing_of(out)
        check("decide exits 0 and records both answers",
              rc == 0 and items_of(root)["ya"]["status"] == "pending"
              and items_of(root)["nb"]["status"] == "blocked", out[-1500:])
        assert_closing(closing, root, "styled", command_lines(out))


def test_one_yes_one_no_one_later_plain():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, queue_items())
        rc, out = run_decide(root, plain=True)
        closing = closing_of(out)
        check("plain: closing is the plain one", "Answered now: 2" in closing, closing)
        assert_closing(closing, root, "plain", command_lines(out))


def test_with_nothing_runnable_the_come_back_command_is_the_last_one():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [waiting("nb", Q_NO), waiting("lt", Q_LATER)])
        inputs = [("[n] ", "n"), ("Anything to add", ""), ("[n] ", "")]
        rc, out = on_tty([sys.executable, str(CEPA_UNTIL), "decide", "fila",
                          "--repo", str(root)], str(root), inputs=inputs, env=ENV,
                         timeout=90)
        closing = closing_of(out)
        check("nothing runnable: no run command", "--for 2h" not in closing, closing)
        check("the one last command is the come-back one",
              last_command(closing) == "cepa run decide fila", closing[-300:])
        check("exactly ONE command line, the come-back one",
              command_lines(out) == ["to come back to these questions: cepa run decide "
                                     "fila"], command_lines(out))


def test_with_nothing_runnable_plain_has_one_command_too():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [waiting("nb", Q_NO), waiting("lt", Q_LATER)])
        env = dict(ENV, CEPA_RUN_COLOR="never", TERM="dumb")
        inputs = [("[q] quit: ", "n"), ("Anything to add", ""), ("[q] quit: ", "")]
        rc, out = on_tty([sys.executable, str(CEPA_UNTIL), "decide", "fila",
                          "--repo", str(root)], str(root), inputs=inputs, env=env,
                         timeout=90)
        closing = closing_of(out)
        check("plain nothing runnable: the plain closing", "Answered now: 1" in closing,
              closing)
        check("plain nothing runnable: exactly ONE command line, the come-back one",
              command_lines(out) == ["To come back to these questions: cepa run decide "
                                     "fila"], command_lines(out))


def test_the_i_key_says_it_waits_and_names_the_item_it_waits_for():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [waiting("wi", Q_YES), item("tg")])
        rc, out = on_tty([sys.executable, str(CEPA_UNTIL), "decide", "fila",
                          "--repo", str(root)], str(root), env=ENV, timeout=90, inputs=[
            ("[i] not yet, it waits for another item", "i"),
            ("It waits for which item?", "tg")])
        closing = closing_of(out)
        check("i: decide exits 0 and the item waits for tg",
              rc == 0 and items_of(root)["wi"].get("blocked_by") == ["tg"], out[-1500:])
        check("i: the answer line says it waits",
              "answer: not yet, waits for another item" in closing, closing)
        check("i: the effect names the item it waits for",
              "effect: back to the queue; waits for tg and runs by itself after it is "
              "done" in closing, closing)


def test_the_d_key_says_dropped_and_what_that_means():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [waiting("dr", Q_YES), item("other")])
        rc, out = on_tty([sys.executable, str(CEPA_UNTIL), "decide", "fila",
                          "--repo", str(root)], str(root), env=ENV, timeout=90, inputs=[
            ("[n] ", "d"), ("Why", "duplicado")])
        closing = closing_of(out)
        check("d: decide exits 0 and the item is dropped",
              rc == 0 and items_of(root)["dr"]["status"] == "dropped", out[-1500:])
        check("d: the answer line says dropped", "answer: dropped" in closing, closing)
        check("d: the effect says no run touches it",
              "effect: dropped; no run touches it" in closing, closing)


def test_all_path_labels_each_item_with_its_queue_and_writes_asked_answer_effect():
    with tempfile.TemporaryDirectory() as tmp:
        root, paths = al._repo(tmp, {"fa": [waiting("ia", Q_YES)],
                                     "fb": [waiting("ib", Q_NO)]})
        env = al._tty_env(tmp)
        for v in ("CEPA_RUN", "CEPA_UNTIL_RUN", "COLUMNS", "LINES"):
            env.pop(v, None)
        env.update({k: ENV[k] for k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL",
                                        "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL")})
        env["CEPA_RUN_READER"] = "off"
        rc, out = on_tty([sys.executable, str(CEPA_UNTIL), "decide", "--all",
                          "--repo", str(root)], str(root), env=env, timeout=90, inputs=[
            ("[n] ", "y"), ("Anything to add", ""),
            ("[n] ", "n"), ("Anything to add", "")])
        closing = closing_of(out)
        check("--all: decide exits 0", rc == 0, out[-1500:])
        check("--all: each answered item is labelled queue/id",
              "✓ fa/ia" in closing and "✓ fb/ib" in closing, closing)
        check("--all: queue fa item has asked, answer yes and its effect",
              re.search(rf"fa/ia.*asked: {re.escape(Q_YES)} answer: yes effect: back to "
                        r"the queue", closing) is not None, closing)
        check("--all: queue fb item has asked, answer no and its effect",
              re.search(rf"fb/ib.*asked: {re.escape(Q_NO)} answer: no effect: stays "
                        r"blocked", closing) is not None, closing)
        check("--all: exactly one command line, the run of the one queue that became "
              "runnable",
              command_lines(out) == ["para rodar: cepa run fa --for 2h"],
              command_lines(out))


# ── helpers for the cases below ─────────────────────────────────────────────

LONG_Q = " ".join(f"termo{i}" for i in range(60))        # 60 words, no "?", > 120 chars
LONG_TEXT = " ".join(f"palavra{i}" for i in range(40))   # 389 chars, > CLOSING_ANSWER_MAX


def closing_lines(out):
    """The closing's lines, ANSI and box borders removed, each stripped."""
    lines = [l.replace("│", " ").strip() for l in ANSI.sub("", out).splitlines()]
    found = [max((n for n, l in enumerate(lines) if key in l.lower()), default=-1)
             for key in ("answered now", "not on you")]
    start = min((n for n in found if n >= 0), default=0)
    return lines[start:]


def decide_single(root, inputs, env=None):
    return on_tty([sys.executable, str(CEPA_UNTIL), "decide", "fila", "--repo", str(root)],
                  str(root), inputs=inputs, env=env or ENV, timeout=90)


def decide_all(queues, inputs):
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = al._repo(tmp, queues)
        env = al._tty_env(tmp)
        for v in ("CEPA_RUN", "CEPA_UNTIL_RUN", "COLUMNS", "LINES"):
            env.pop(v, None)
        env.update({k: ENV[k] for k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL",
                                        "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL")})
        env["CEPA_RUN_READER"] = "off"
        return on_tty([sys.executable, str(CEPA_UNTIL), "decide", "--all",
                       "--repo", str(root)], str(root), env=env, timeout=90,
                      inputs=inputs)


Y = [("[n] ", "y"), ("Anything to add", "")]
LATER = [("[n] ", "")]
NO = [("[n] ", "n"), ("Anything to add", "")]


# ── decide --all: ONE command, and a stay-open sentence true for that run ────

def test_all_yes_in_two_queues_ends_with_one_run_all_command_and_the_all_wording():
    rc, out = decide_all({"fa": [waiting("ia", Q_YES), waiting("lt", Q_LATER)],
                          "fb": [waiting("ib", Q_NO)]}, Y + LATER + Y)
    closing = flat("\n".join(closing_lines(out)))
    check("B1: decide --all exits 0", rc == 0, out[-1500:])
    check("B1: exactly ONE command line: the run of every queue",
          command_lines(out) == ["para rodar: cepa run --all --for 2h"], command_lines(out))
    check("B1: the stay-open sentence says the --all run LISTS it (it does not ask)",
          "1 question left for later stays open; the run below lists it at its end"
          in closing, closing)


def test_all_the_run_of_one_queue_does_not_promise_the_items_of_another_queue():
    rc, out = decide_all({"fa": [waiting("ia", Q_YES)],
                          "fb": [waiting("lt", Q_LATER)]}, Y + LATER)
    closing = flat("\n".join(closing_lines(out)))
    check("elsewhere: exactly ONE command: the run of the queue that became runnable",
          command_lines(out) == ["para rodar: cepa run fa --for 2h"], command_lines(out))
    check("elsewhere: the item left for later in the other queue is not promised",
          "1 question left for later in another queue stays open; the run below does "
          "not bring it back" in closing and "lists it" not in closing, closing)


def test_all_nothing_runnable_and_items_left_in_two_queues_gives_decide_all():
    rc, out = decide_all({"fa": [waiting("l1", Q_LATER)], "fb": [waiting("l2", Q_NO)]},
                         LATER + LATER)
    check("B2: exactly ONE command: decide --all",
          command_lines(out) == ["to come back to these questions: cepa run decide --all"],
          command_lines(out))


def test_all_nothing_runnable_and_items_left_in_one_queue_names_that_queue():
    rc, out = decide_all({"fa": [waiting("l1", Q_LATER)], "fb": [item("x")]}, LATER)
    check("one queue left: exactly ONE command: decide <that queue>",
          command_lines(out) == ["to come back to these questions: cepa run decide fa"],
          command_lines(out))


def test_all_a_dropped_item_in_another_queue_does_not_hold_that_queue_for_the_come_back():
    # fa keeps one question for later; fb's item is dropped (answered, but NOT a kept
    # "no"), so only fa still holds a question and the come-back command names fa.
    rc, out = decide_all({"fa": [waiting("l1", Q_LATER)], "fb": [waiting("dr", Q_YES)]},
                         LATER + [("[n] ", "d"), ("Why", "duplicado")])
    check("dropped elsewhere: decide --all exits 0", rc == 0, out[-1500:])
    check("dropped elsewhere: exactly ONE command: decide <the queue that holds a question>",
          command_lines(out) == ["to come back to these questions: cepa run decide fa"],
          command_lines(out))
    check("dropped elsewhere: decide --all is not offered as a command",
          not any("decide --all" in l for l in command_lines(out)), command_lines(out))


def test_all_only_a_kept_no_brings_the_come_back_command_of_its_queue():
    rc, out = decide_all({"fa": [waiting("ib", Q_NO)], "fb": [item("x")]}, NO)
    check("--all kept no: exactly ONE command: decide <its queue>",
          command_lines(out) == ["to come back to these questions: cepa run decide fa"],
          command_lines(out))


# ── what the closing says per answer ────────────────────────────────────────

def test_typed_answers_and_the_asked_line_are_shown_whole_and_cut():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [waiting("wa", Q_YES), waiting("wb", LONG_Q)])
        typed = [("[n] ", "w"), ("Your answer, in one line", "Aguardar o fornecedor"),
                 ("[y/N]", "y")]
        second = [("[n] ", "w"), ("Your answer, in one line", LONG_TEXT), ("[y/N]", "y")]
        rc, out = decide_single(root, typed + second)
        lines = closing_lines(out)
        check("w: decide exits 0 and both items went back", rc == 0
              and items_of(root)["wa"]["status"] == "pending"
              and items_of(root)["wb"]["status"] == "pending", out[-1500:])
        check("B3: the typed text is shown in quotes",
              'answer: "Aguardar o fornecedor"' in lines, lines)
        check("B3: a long typed text is cut at CLOSING_ANSWER_MAX with an ellipsis",
              f'answer: "{LONG_TEXT[:159]}…"' in lines
              and not any(LONG_TEXT[:170] in l for l in lines), lines)
        check("S4: the asked line is EXACTLY the question, without its Recomendo tail",
              f"asked: {Q_YES}" in lines
              and not any("Recomendo" in l for l in lines), lines)
        check("S4: a long question with no ? is cut at CLOSING_QUESTION_MAX",
              f"asked: {LONG_Q[:119]}…" in lines, lines)


def test_an_item_answered_twice_shows_the_last_answer():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [waiting("tw", Q_YES)])
        decide_single(root, NO)
        rc, out = decide_single(root, Y)
        lines = closing_lines(out)
        check("S7: the first answer was a kept no, the second a yes",
              rc == 0 and items_of(root)["tw"]["status"] == "pending", out[-1500:])
        check("S7: the closing shows the LAST answer (yes), not the first",
              "answer: yes" in lines and "answer: no" not in lines
              and "effect: back to the queue" in lines, lines)


def test_only_a_kept_no_with_nothing_else_brings_the_come_back_command():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [waiting("nb", Q_NO)])
        rc, out = decide_single(root, NO)
        check("S8: only a kept no, nothing later, nothing runnable: the come-back command",
              command_lines(out) == ["to come back to these questions: cepa run decide "
                                     "fila"], command_lines(out))


def test_not_on_you_item_that_waits_for_a_later_item_names_it():
    dep2 = item("dep2")
    dep2["blocked_by"] = ["lt"]
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [dep2, waiting("ya", Q_YES), waiting("lt", Q_LATER)])
        rc, out = decide_single(root, Y + LATER)
        text = flat("\n".join(closing_lines(out)))
        check("S10: the Not on you line names the later item that holds dep2",
              re.search(r"Not on you \(1\): dep2 \([^)]*held by lt\)", text) is not None
              or re.search(r"not on you \(1\): dep2 \([^)]*held by lt\)", text.lower())
              is not None, text)


def routed(ident, question):
    it = item(ident, human_pending="falta algo de fora")
    it["owner_question"] = f"{question} Recomendo sim: sim"
    it["route_kind"] = "external-block"
    return it


def test_the_launch_closing_shows_asked_answer_effect_and_the_subject_left_for_later():
    """S11: the closing of the questions asked at the START of a run (the caller in the
    run's launch, not `decide`)."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [routed("ya", Q_YES), routed("nb", Q_NO),
                                routed("lt", Q_LATER)])
        env = dec.env_do_run(tmp, root, fake_claude(tmp, "pass"))
        env["CEPA_RUN_ANSWER_WAIT"] = "20"
        rc, out = on_tty(
            [sys.executable, str(CEPA_UNTIL), "fila", "--repo", str(root), "--for", "2h",
             "--no-verify", "--no-analysis"], str(root), env=env, timeout=90,
            inputs=[("[w] I write the answer", "y"), ("Anything to add", ""),
                    ("[w] I write the answer", "n"), ("Anything to add", ""),
                    ("[w] I write the answer", "")])
        lines = closing_lines(out)
        check("S11 launch: the run exits 0", rc == 0, out[-1500:])
        check("S11 launch: the yes shows its question, answer and effect",
              f"asked: {Q_YES}" in lines and "answer: yes" in lines
              and "effect: back to the queue" in lines, lines)
        check("S11 launch: the no shows its question, answer and effect",
              f"asked: {Q_NO}" in lines and "answer: no" in lines
              and any(l.startswith("effect: stays") for l in lines), lines)
        check("S11 launch: the item left for later shows its subject",
              f"○ lt · {Q_LATER}" in lines, lines)


# ── the pure helpers of the closing ─────────────────────────────────────────

def test_helpers_held_by_answer_effect_and_the_stay_open_sentence():
    m = load_module()
    check("S1: three holders are all named, with no tail",
          m.held_by_text(["C3-14", "C3-15", "C3-2"]) == "C3-14, C3-15, C3-2",
          m.held_by_text(["C3-14", "C3-15", "C3-2"]))
    check("S1: five holders name three and count the rest",
          m.held_by_text(["a", "b", "c", "d", "e"]) == "a, b, c and 2 more",
          m.held_by_text(["a", "b", "c", "d", "e"]))
    check("S1: four holders say 'and 1 more'",
          m.held_by_text(["a", "b", "c", "d"]) == "a, b, c and 1 more")
    check("S2: the unaccented 'ainda nao:' is the waits answer",
          m.answer_words("ainda nao: tg") == "not yet, waits for another item"
          and m.answer_words("Ainda não: tg") == "not yet, waits for another item")
    check("S3: a bare 'não' / 'nao' is no",
          m.answer_words("não") == "no" and m.answer_words("nao") == "no"
          and m.answer_words("não: ainda não") == "no")
    check("S4: free text comes back in quotes, cut at CLOSING_ANSWER_MAX",
          m.answer_words("aguardar") == '"aguardar"'
          and m.answer_words("x" * 300) == '"' + "x" * 159 + '…"'
          and m.answer_words("x" * 160) == '"' + "x" * 160 + '"')
    check("S4: the question loses its Recomendo tail and stops at the first ?",
          m.short_question("Fecha? Ou nao? Recomendo sim: sim") == "Fecha?"
          and m.short_question("Fecha o card Recomendo nao: porque") == "Fecha o card"
          and m.short_question("a" * 300) == "a" * 119 + "…")
    check("S5: an item that closed as done says so",
          m.effect_words({}, {"outcome": "done"}, "") == "closed as done")
    check("S6: a kept item held by another says by whom",
          m.effect_words({"blocked_by": ["lt"]}, {"kept": True, "outcome": "blocked"}, "")
          == "stays blocked; held by lt; the question is asked again at the next decide")
    check("S6: a kept item that nothing holds says so",
          m.effect_words({}, {"kept": True, "outcome": "blocked"}, "")
          == "stays blocked; no item holds it; the question is asked again at the next "
             "decide")
    run_fila = [("fila", "i", "t")]
    check("S9: two questions left for later: plural",
          m.Panel._stay_open(["a: x", "b: y"], False, run_fila)
          == "2 questions left for later stay open; the run below brings them back at "
             "its end", m.Panel._stay_open(["a: x", "b: y"], False, run_fila))
    check("S9: --all run lists them (plural too)",
          m.Panel._stay_open(["fa/a: x", "fb/b: y"], False,
                             [("fa", "i", "t"), ("fb", "j", "u")])
          == "2 questions left for later stay open; the run below lists them at its end")


def main():
    print("cepa run decide: o fechamento mostra as respostas e o que vem depois\n")
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"{name}:")
            fn()
    print()
    if FAILURES:
        print(f"✗ {len(FAILURES)} falha(s): {', '.join(FAILURES)}")
        return 1
    print("✓ tudo verde")
    return 0


if __name__ == "__main__":
    sys.exit(main())
