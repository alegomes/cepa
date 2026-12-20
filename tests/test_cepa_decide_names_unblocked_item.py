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
import shutil
import stat
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import item, build_repo, CEPA_UNTIL  # noqa: E402
from test_cepa_until_decide import on_tty, items_of  # noqa: E402
import test_cepa_until_all as al  # noqa: E402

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
        offered = closing.split(HEADER, 1)[-1]
        check("a single queue labels the item by its id alone, with the title beside it",
              "df10 · item df10" in offered and "fila/df10" not in offered, closing)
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


def decide_all_with(tmp, root, n_cards, extra_env=None, cmd=None):
    """`cepa run decide --all` on a pty, answering sim to `n_cards` cards."""
    env = al._tty_env(tmp)
    for v in ("CEPA_RUN", "CEPA_UNTIL_RUN", "COLUMNS", "LINES"):
        env.pop(v, None)
    env.update(ENV_GIT)
    env["CEPA_RUN_READER"] = "off"
    env.update(extra_env or {})
    inputs = [x for _ in range(n_cards) for x in (("[n] ", "y"), ("Anything to add", ""))]
    cmd = cmd or str(CEPA_UNTIL)
    return on_tty([sys.executable, cmd, "decide", "--all", "--repo", str(root)],
                  str(root), inputs=inputs, env=env, timeout=90)


ENV_GIT = {k: ENV[k] for k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL",
                               "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL")}


def titled(ident, title, **kw):
    it = waiting(ident, **kw)
    it["title"] = title
    return it


def test_all_names_each_item_under_its_own_queue_with_its_own_command():
    with tempfile.TemporaryDirectory() as tmp:
        root, paths = al._repo(tmp, {
            "fila1": [titled("df10", "lote um"), titled("df11", "lote dois")],
            "fila2": [titled("df10", "lote tres")]})
        rc, out = decide_all_with(tmp, root, 3)
        closing = closing_of(out)
        offered = closing.split(HEADER, 1)[-1]
        check("decide --all exits 0", rc == 0, out[-1500:])
        check("every item went back to pending",
              all(it["status"] == "pending" for p in paths.values()
                  for it in __import__("yaml").safe_load(p.read_text())["items"]), out[-1500:])
        check("the offer exists", HEADER in closing, closing)
        lines = ["fila1/df10 · lote um", "fila1/df11 · lote dois",
                 "cepa run fila1 --for 2h", "fila2/df10 · lote tres",
                 "cepa run fila2 --for 2h"]
        check("each item and each command appears exactly once",
              all(offered.count(l) == 1 for l in lines), offered)
        pos = [offered.find(l) for l in lines]
        check("order: queue 1 items, its command, queue 2 item, its command",
              all(p >= 0 for p in pos) and pos == sorted(pos), (pos, offered))
        check("the label carries the queue, not the bare id",
              " df10 · lote tres" not in offered.replace("fila2/df10", ""), offered)
        check("it never writes the launcher with a hyphen", "cepa-run fila" not in offered,
              offered)


def test_the_queue_is_named_by_its_folder_even_when_the_file_says_another_name():
    """`ready` reports each queue by its `queue:` field and its path; the offer names the
    folder (what `cepa run <fila>` takes), so a stale `queue:` field cannot misdirect it."""
    with tempfile.TemporaryDirectory() as tmp:
        root, paths = al._repo(tmp, {"fila1": [titled("df10", "lote um")]})
        p = paths["fila1"]
        p.write_text(p.read_text().replace("queue: fila1", "queue: velho"))
        al._git(root, "commit", "-qam", "stale queue field")
        rc, out = decide_all_with(tmp, root, 1)
        offered = closing_of(out).split(HEADER, 1)[-1]
        check("decide --all exits 0", rc == 0, out[-1500:])
        check("the offer names the folder, not the stale field",
              "df10 · lote um" in offered and "cepa run fila1 --for 2h" in offered
              and "velho" not in offered, offered)


def test_the_closing_without_a_colour_terminal_still_offers():
    """Plain closing (`Panel` not `enabled`): the same offer, in the plain branch."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [waiting("df10")])
        env = dict(ENV, CEPA_RUN_COLOR="never", TERM="dumb")
        inputs = [("[q] quit: ", "y"), ("Anything to add", "")]
        rc, out = on_tty([sys.executable, str(CEPA_UNTIL), "decide", "fila",
                          "--repo", str(root)], str(root), inputs=inputs, env=env,
                         timeout=90)
        text = flat(out)
        check("plain mode: closing is the plain one", "Answered now: 1" in text, text[-1500:])
        offered = text.split(HEADER, 1)[-1]
        check("plain mode: the item and the command are offered",
              HEADER in text and "df10 · item df10" in offered
              and "cepa run fila --for 2h" in offered, text[-1500:])


def test_a_failing_ready_query_gives_no_offer_and_no_traceback():
    """`cepa-queue ready` fails: the sim still lands, decide exits as before, the
    closing offers nothing and prints no traceback. The failure is faked with a copy
    of `bin/` whose `cepa-queue` fails on `ready` and defers to the real one else."""
    with tempfile.TemporaryDirectory() as tmp:
        real_bin = Path(CEPA_UNTIL).resolve().parent
        fake_bin = Path(tmp) / "bin"
        shutil.copytree(real_bin, fake_bin, ignore=shutil.ignore_patterns("__pycache__"))
        for sib in ("hooks", "_vendor"):
            (Path(tmp) / sib).symlink_to(real_bin.parent / sib)
        wrapper = fake_bin / "cepa-queue"
        wrapper.write_text(
            f"#!{sys.executable}\n"
            "import subprocess, sys\n"
            "if len(sys.argv) > 1 and sys.argv[1] == 'ready':\n"
            "    sys.stderr.write('ready quebrou\\n'); sys.exit(3)\n"
            f"sys.exit(subprocess.call([sys.executable, {str(real_bin / 'cepa-queue')!r}]"
            " + sys.argv[1:]))\n")
        wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR)
        root = build_repo(tmp, [waiting("df10")])
        rc, out = on_tty([sys.executable, str(fake_bin / "cepa-run"), "decide", "fila",
                          "--repo", str(root)], str(root),
                         inputs=[("[n] ", "y"), ("Anything to add", "")], env=ENV, timeout=90)
        closing = closing_of(out)
        check("the sim still lands and decide exits 0",
              rc == 0 and items_of(root)["df10"]["status"] == "pending", out[-1500:])
        check("the closing still closes", "answered now 1" in closing.lower(), closing)
        check("no offer", HEADER not in closing and "cepa run fila" not in closing, closing)
        check("no traceback", "Traceback" not in out, out[-1500:])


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
