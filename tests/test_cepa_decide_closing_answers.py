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
from test_cepa_until_decide import on_tty, items_of  # noqa: E402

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


def last_command(closing):
    found = re.findall(r"cepa[ -]run (?:decide )?\S+(?: --for 2h)?", closing)
    return found[-1] if found else ""


def assert_closing(closing, root, label):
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
          len(re.findall(r"(?i)para rodar: cepa run fila --for 2h", closing)) == 1
          and not re.search(r"(?i)come back to these questions: cepa", closing)
          and len(re.findall(r"(?i)para rodar: cepa run", closing)) == 1, closing)
    check(f"{label}: what was left says it stays open, with no command",
          "1 question left for later stays open; the run below asks again at its end" in closing
          and 'your "no" is kept; the run below does not ask it again' in closing, closing)


def test_one_yes_one_no_one_later_styled():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, queue_items())
        rc, out = run_decide(root)
        closing = closing_of(out)
        check("decide exits 0 and records both answers",
              rc == 0 and items_of(root)["ya"]["status"] == "pending"
              and items_of(root)["nb"]["status"] == "blocked", out[-1500:])
        assert_closing(closing, root, "styled")


def test_one_yes_one_no_one_later_plain():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, queue_items())
        rc, out = run_decide(root, plain=True)
        closing = closing_of(out)
        check("plain: closing is the plain one", "Answered now: 2" in closing, closing)
        assert_closing(closing, root, "plain")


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
              len(re.findall(r"(?i)come back to these questions: cepa run decide fila",
                             closing)) == 1
              and not re.search(r"(?i)para rodar", closing), closing)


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
              len(re.findall(r"To come back to these questions: cepa run decide fila",
                             closing)) == 1 and "para rodar" not in closing, closing)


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
              len(re.findall(r"(?i)para rodar: cepa run", closing)) == 1
              and "para rodar: cepa run fa --for 2h" in closing, closing)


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
