#!/usr/bin/env python3
"""The question card of `cepa run decide` shows the context first.

Feedback fb-20261126-3 (2026-11-26): the owner read why the item stopped and
the question before knowing what the item was about. The "Context" label now
comes right after the id and title, before "Stopped because".

Run through `tests/run-all.sh --quick test_cepa_decide_card_context_first`.
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until_decide import load_module  # noqa: E402

FAILURES = []
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def render(color, with_context=True):
    m = load_module(color=color)
    deferred_ones = [
        {"id": "S5", "title": "Pipeline marks blank page",
         "reason": "human_pending", "question": None,
         "human_pending": "run the 20 batches", "evidence": "x"},
    ]
    item_analysis = {"pergunta": "Do I leave the 20 batches for after the merge?",
                     "instrucao": "resume from the side branch",
                     "recomendo": "sim", "porque": "only possible after merge"}
    if with_context:
        item_analysis["contexto"] = "The code is ready on a side branch."
    analysis = {"itens": {"S5": item_analysis}}
    answers = iter(["y", ""])
    screen = []
    m.decide(Path("/nao/existe"), "fila", "run1", {}, deferred_ones, analysis,
             question=lambda _p: next(answers, ""), output=screen.append,
             answer=lambda i, t, keep=False: (0, "ok"))
    return ANSI.sub("", "\n".join(screen))


def test_context_comes_first_in_both_renderings():
    for name, color, question in (("plain", "nunca", "Question:"),
                                  ("panel", "sempre", "? Do I")):
        text = render(color)
        markers = ("Context", "Stopped because", "Left for you", question,
                   "If yes,", "Recommend yes")
        pos = [text.find(s) for s in markers]
        check(f"{name}: Context < Stopped because < Left for you < question "
              f"< If yes < Recommend yes",
              all(p >= 0 for p in pos) and pos == sorted(pos), (pos, text))


def test_no_context_means_no_label_and_card_opens_with_stopped_because():
    for name, color in (("plain", "nunca"), ("panel", "sempre")):
        text = render(color, with_context=False)
        check(f"{name}: no Context label", "Context" not in text, text)
        check(f"{name}: still has Stopped because",
              "Stopped because" in text, text)
        first_label = min(text.find(s) for s in ("Stopped because", "Left for you")
                          if s in text)
        check(f"{name}: Stopped because is the first label",
              first_label == text.find("Stopped because"), text)


def main():
    for n, fn in sorted(globals().items()):
        if n.startswith("test_") and callable(fn):
            print(f"{n}:")
            fn()
    if FAILURES:
        print(f"FAILED {len(FAILURES)}: {', '.join(FAILURES)}")
        return 1
    print("all green")
    return 0


if __name__ == "__main__":
    sys.exit(main())
