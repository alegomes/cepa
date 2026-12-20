#!/usr/bin/env python3
"""A "sim" to a precondition ends `cepa run decide` naming the item it freed and the
`cepa run` that executes it (feedback fb-20261210-1).

Origin (owner, 2026-12-10): `decide` asked "o lote chegou?", the owner answered sim, the
item went back to `pending` and Cepa stopped there: nothing on screen said the item was
now ready nor how to run it. The closing now names each item the answers made runnable
and shows the command. It only names and shows: it starts nothing and does not ask
"rodo agora?".

Against the real `cepa run decide`, on a pty, in a real git repo:
  - a sim to a precondition: the closing names the item and the `cepa run <queue>`;
  - a sim to an item that is still held (waits on another open item): no offer;
  - a "não": no offer, the item stays as it was;
  - the offer starts nothing (no run folder, the item is still `pending`).
"""
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import item, build_repo, CEPA_UNTIL  # noqa: E402
from test_cepa_until_decide import on_tty, items_of  # noqa: E402

FAILURES = []

ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
for v in ("CEPA_RUN", "CEPA_UNTIL_RUN", "CEPA_AUTONOMOUS_RUN_ID", "CLAUDE_AUTONOMOUS_RUN_ID",
          "COLUMNS", "LINES"):
    ENV.pop(v, None)

QUESTION = "O lote de faturamento já chegou?"
HEADER = "prontos para rodar agora:"


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def flat(text):
    return " ".join(re.sub(r"\x1b\[[0-9;]*m", "", text).replace("│", " ").split())


def waiting(ident, blocked_by=(), question=QUESTION):
    """An item stuck on a precondition only the owner can confirm."""
    it = item(ident, status="blocked")
    it["blocked_by"] = list(blocked_by)
    it["evidence"] = "espera o lote chegar"
    it["owner_question"] = f"{question} Recomendo sim: ele chegou"
    it["owner_summary"] = {"impede": "o lote ainda não chegou",
                           "se_sim": "o item volta à fila e pode rodar",
                           "se_nao": "o item fica parado"}
    return it


def decide_with(root, *keys):
    """`cepa run decide fila` on a pty, one key per card, in queue order."""
    inputs = [x for key in keys for x in (("[n] ", key), ("Anything to add", ""))]
    return on_tty([sys.executable, str(CEPA_UNTIL), "decide", "fila", "--repo", str(root)],
                  str(root), inputs=inputs, env=ENV, timeout=90)


def closing_of(out):
    text = flat(out)
    i = text.lower().rfind("answered now")
    return text[i:] if i >= 0 else text


def test_sim_to_a_precondition_names_the_item_and_the_command():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [waiting("df10")])
        rc, out = decide_with(root, "y")
        closing = closing_of(out)
        check("decide exits 0", rc == 0, out[-1500:])
        check("the item went back to pending",
              items_of(root)["df10"]["status"] == "pending", items_of(root)["df10"])
        check("the closing names the item that became runnable",
              HEADER in closing and "df10" in closing.split(HEADER, 1)[-1], closing)
        check("the closing shows the command that runs it",
              "cepa run fila --for 2h" in closing, closing)
        check("it never writes the launcher with a hyphen", "cepa-run fila" not in closing,
              closing)
        check("it only offers: no question, nothing started",
              "rodo agora" not in closing and "?" not in closing.split(HEADER, 1)[-1]
              and items_of(root)["df10"]["status"] == "pending", closing)


def test_sim_to_an_item_still_held_does_not_promise_it_runs():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [waiting("antes", question="O contrato foi assinado?"),
                                waiting("df10", blocked_by=["antes"])])
        rc, out = decide_with(root, "n", "y")
        closing = closing_of(out)
        check("decide exits 0 and the item is pending",
              rc == 0 and items_of(root)["df10"]["status"] == "pending", out[-1500:])
        check("no offer: `antes` stays stuck, so the run would skip df10",
              HEADER not in closing and "cepa run fila" not in closing, closing)


def test_a_nao_does_not_offer_anything():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [waiting("df10")])
        rc, out = decide_with(root, "n")
        closing = closing_of(out)
        check("decide exits 0 and the item stays blocked",
              rc == 0 and items_of(root)["df10"]["status"] == "blocked", out[-1500:])
        check("no offer", HEADER not in closing and "cepa run fila" not in closing, closing)


def main():
    print("cepa run decide: o sim a uma pré-condição nomeia o item destravado\n")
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
