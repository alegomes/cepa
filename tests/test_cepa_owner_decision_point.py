#!/usr/bin/env python3
"""An owner decision left open on an item becomes a question before the item returns
to the queue (feedback fb-20261209-3, point C; BACKLOG "O run pergunta ao dono o que
é dependência entre itens e deixa decisões reais sem pergunta", part 3).

Origin: an item has ONE question slot (`owner_question`). When a run left two owner
decisions open, one became the question and the other stayed as `--open-point` prose;
the owner's "sim" to the first returned the item to `pending` and the next run took it
with a decision nobody asked (C3-3: pixel ceiling and an unchecked CVE open while the
"sim" on a waiver sent it back).

What this file pins, against the real CLIs, on a pty where `answer` needs one:
  - `finish --owner-decision "<closed question?>"` records an open point marked
    `do_dono: true`; refused (nothing written) without `?`, with codes, too long, with
    `--status done`, and with `--status pending` when no question or route is opened;
  - `answer` does not return an item with a decision still un-asked to `pending`: it
    stays `blocked`, the decision becomes the question, the answered one is resolved;
    the last answer returns it to `pending`; a kept "não" leaves the point open;
  - `batch` does not hand such an item to a run;
  - a plain `--open-point` is unchanged (the first answer returns the item);
  - `show` marks the point as the owner's;
  - `cepa run decide` closes saying the item still has a decision waiting, and ends
    with the single come-back command.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import item, build_repo, CEPA_UNTIL  # noqa: E402
from test_cepa_until_decide import CEPA_PLAN, on_tty, items_of  # noqa: E402

FAILURES = []

ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
for v in ("CEPA_RUN", "CEPA_UNTIL_RUN", "CEPA_AUTONOMOUS_RUN_ID", "CLAUDE_AUTONOMOUS_RUN_ID",
          "COLUMNS", "LINES"):
    ENV.pop(v, None)

Q0 = "A imagem de produção já foi aprovada?"
D1 = "Fixo o teto de pixels da imagem de leitura em 40 milhões?"
D2 = "Consulto o aviso de segurança da biblioteca de PDF antes de entregar?"


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def flat(text):
    return " ".join(re.sub(r"\x1b\[[0-9;]*m", "", text).replace("│", " ").split())


def finish(root, ident, *extra):
    p = subprocess.run([sys.executable, str(CEPA_PLAN), "finish", "fila", ident,
                        "--repo", str(root)] + list(extra),
                       capture_output=True, text=True, env=ENV)
    return p.returncode, p.stdout + p.stderr


def finish_blocked(root, ident="a1", *extra):
    return finish(root, ident, "--status", "blocked", "--evidence", "o resto passou",
                  "--blocker", "a aprovação da imagem depende de você",
                  "--question", Q0, "--if-yes", "o trabalho segue", "--if-no", "o trabalho espera",
                  *extra)


def answer(root, ident, text, *extra):
    return on_tty([sys.executable, str(CEPA_PLAN), "answer", "fila", ident,
                   "--answer", text, "--repo", str(root)] + list(extra),
                  str(root), env=ENV)


def plan_text(root):
    return (root / ".claude" / "programs" / "fila" / "plan.yaml").read_text()


def batch_ids(root):
    p = subprocess.run([sys.executable, str(CEPA_PLAN), "batch", "fila", "--json",
                        "--repo", str(root)], capture_output=True, text=True, env=ENV)
    return [str(x.get("id")) for x in json.loads(p.stdout).get("batch") or []]


def open_of(it):
    return [p for p in it.get("pendencias") or [] if not p.get("resolvida_em")]


def two_decisions(root):
    return finish_blocked(root, "a1", "--owner-decision", D1, "--owner-decision", D2)


def test_finish_records_owner_decisions_as_marked_points():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        rc, out = two_decisions(root)
        it = items_of(root)["a1"]
        pts = it.get("pendencias") or []
        check("finish exits 0", rc == 0, out)
        check("two open points, in order, each marked do_dono",
              [p.get("texto") for p in pts] == [D1, D2]
              and all(p.get("do_dono") is True and not p.get("resolvida_em") for p in pts),
              pts)
        check("the item keeps its own question", it.get("owner_question", "").startswith(Q0), it)


def test_plain_open_point_is_not_marked():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        rc, out = finish_blocked(root, "a1", "--open-point", "um aviso qualquer")
        pts = items_of(root)["a1"].get("pendencias") or []
        check("a plain --open-point has no do_dono mark", rc == 0 and len(pts) == 1
              and not pts[0].get("do_dono"), (out, pts))


def test_two_owner_decisions_are_asked_one_at_a_time():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        two_decisions(root)
        rc, out = answer(root, "a1", "sim: aprovada")
        it = items_of(root)["a1"]
        check("first sim exits 0", rc == 0, out)
        check("first sim: the item stays blocked, not returned to the queue",
              it["status"] == "blocked", it)
        check("first sim: decision 1 is now the question",
              (it.get("owner_question") or "").startswith(D1), it.get("owner_question"))
        check("first sim: the question has a summary the decide screen can show",
              isinstance(it.get("owner_summary"), dict)
              and it["owner_summary"].get("impede") and it["owner_summary"].get("se_sim")
              and it["owner_summary"].get("se_nao"), it.get("owner_summary"))
        check("first sim: the printed line says it still has a decision of the owner",
              "decisão" in flat(out) and "não foi devolvido à fila" in flat(out), out)
        check("first sim: both points still open", len(open_of(it)) == 2, it.get("pendencias"))
        check("first sim: the evidence says why it was not returned",
              "decisão" in (it.get("evidence") or "") and "não voltou para a fila" in (it.get("evidence") or ""),
              (it.get("evidence") or ""))
        check("first sim: owner_answers outcome is the real status",
              (it.get("owner_answers") or [{}])[-1].get("outcome") == "blocked", it.get("owner_answers"))

        rc, out = answer(root, "a1", "sim: pode fixar")
        it = items_of(root)["a1"]
        check("second answer: still blocked, decision 2 is the question",
              rc == 0 and it["status"] == "blocked"
              and (it.get("owner_question") or "").startswith(D2), (out, it))
        done_pts = [p for p in it.get("pendencias", []) if p.get("resolvida_em")]
        check("second answer: point 1 is resolved with the owner's answer as `como`",
              [p["texto"] for p in done_pts] == [D1]
              and done_pts[0].get("como") == "sim: pode fixar"
              and [p["texto"] for p in open_of(it)] == [D2], it.get("pendencias", []))

        rc, out = answer(root, "a1", "sim: pode consultar")
        it = items_of(root)["a1"]
        check("third answer: the item returns to pending", rc == 0
              and it["status"] == "pending", (out, it))
        check("third answer: both points resolved, no question left",
              not open_of(it) and "owner_question" not in it
              and [p.get("como") for p in it.get("pendencias", [])]
              == ["sim: pode fixar", "sim: pode consultar"], it)
        check("three owner_answers, the outcomes blocked, blocked, pending",
              [a.get("outcome") for a in it.get("owner_answers", [])]
              == ["blocked", "blocked", "pending"], it.get("owner_answers"))


def test_batch_does_not_hand_the_item_while_a_decision_is_unasked():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        two_decisions(root)
        answer(root, "a1", "sim: aprovada")
        check("after the first sim the batch does not take the item",
              "a1" not in batch_ids(root), batch_ids(root))
        answer(root, "a1", "sim: pode fixar")
        check("after the second sim it still does not",
              "a1" not in batch_ids(root), batch_ids(root))
        answer(root, "a1", "sim: pode consultar")
        check("after the last answer the batch takes it", "a1" in batch_ids(root),
              batch_ids(root))


def test_a_kept_no_on_a_promoted_decision_leaves_the_point_open():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        two_decisions(root)
        answer(root, "a1", "sim: aprovada")
        rc, out = answer(root, "a1", "não: ainda não decidi", "--keep")
        it = items_of(root)["a1"]
        check("kept no: exits 0, stays blocked, the question is still decision 1",
              rc == 0 and it["status"] == "blocked"
              and (it.get("owner_question") or "").startswith(D1), (out, it))
        check("kept no: both points still open", len(open_of(it)) == 2, it.get("pendencias", []))
        rc, out = answer(root, "a1", "sim: pode fixar")
        it = items_of(root)["a1"]
        check("then a sim resolves decision 1 and asks decision 2",
              it["status"] == "blocked" and (it.get("owner_question") or "").startswith(D2)
              and [p["texto"] for p in open_of(it)] == [D2], (out, it))


def test_drop_still_drops():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        two_decisions(root)
        rc, out = answer(root, "a1", "descartado: não vale mais", "--drop")
        check("--drop drops the item as before", rc == 0
              and items_of(root)["a1"]["status"] == "dropped", out)


def test_a_plain_open_point_returns_to_pending_on_the_first_answer():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        finish_blocked(root, "a1", "--open-point", "o aviso de segurança não foi lido")
        rc, out = answer(root, "a1", "sim: aprovada")
        it = items_of(root)["a1"]
        check("plain open point: first sim returns the item to pending",
              rc == 0 and it["status"] == "pending" and "owner_question" not in it, (out, it))
        check("plain open point: the point stays open for the next run",
              len(open_of(it)) == 1, it.get("pendencias"))


def test_a_pending_item_with_a_route_asks_the_next_decision_too():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        rc, out = finish(root, "a1", "--status", "pending", "--evidence", "ficou uma rota",
                         "--human-pending", "Aprovar a imagem de produção",
                         "--route-kind", "open-question", "--question", Q0,
                         "--if-yes", "o trabalho segue", "--if-no", "o trabalho espera",
                         "--if-no-item", "nenhum", "--owner-decision", D1)
        check("pending with a route accepts an owner decision", rc == 0, out)
        rc, out = answer(root, "a1", "sim: aprovada")
        it = items_of(root)["a1"]
        check("route closed on a pending item: the item goes blocked asking decision 1",
              rc == 0 and it["status"] == "blocked" and it.get("human_pending") is None
              and (it.get("owner_question") or "").startswith(D1), (out, it))


def test_finish_refusals_write_nothing():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        before = plan_text(root)
        cases = [
            ("no question mark", ["--status", "blocked", "--owner-decision",
                                  "Fixo o teto de pixels"], "?"),
            ("with a card key", ["--status", "blocked", "--owner-decision",
                                 "Fecho o WEGO-2550 sem card?"], "card"),
            ("too long", ["--status", "blocked", "--owner-decision",
                          " ".join(["palavra"] * 40) + "?"], "palavras"),
            ("empty", ["--status", "blocked", "--owner-decision", "  "], "?"),
            ("with done", ["--status", "done", "--owner-decision", D1], "human-pending"),
            ("pending without a question", ["--status", "pending", "--owner-decision", D1],
             "blocked"),
        ]
        for label, args, word in cases:
            if "--blocker" not in args and "blocked" in args:
                args = args + ["--blocker", "depende de você", "--question", Q0,
                               "--if-yes", "segue", "--if-no", "espera"]
            rc, out = finish(root, "a1", "--evidence", "prova", *args)
            check(f"refused: {label}", rc == 2 and word in out, (rc, out))
            check(f"refused: {label}: nothing written", plan_text(root) == before)
        rc, out = finish(root, "a1", "--status", "pending", "--evidence", "espera",
                         "--wait-for", "zz", "--owner-decision", D1)
        check("refused: --wait-for with an owner decision", rc == 2
              and plan_text(root) == before, (rc, out))


def test_a_decision_with_no_real_question_before_the_mark_is_refused():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        before = plan_text(root)
        for bad in ("?", "  ?  ", "ok?", "Fixo isso?"):
            rc, out = finish_blocked(root, "a1", "--owner-decision", bad)
            check(f"refused: {bad!r}", rc == 2 and "3 palavras" in out, (rc, out))
            check(f"refused: {bad!r}: nothing written", plan_text(root) == before)
        rc, out = finish_blocked(root, "a1", "--owner-decision", D1)
        pts = items_of(root)["a1"].get("pendencias") or []
        check("a normal question is still accepted", rc == 0 and [p.get("texto") for p in pts] == [D1],
              (rc, out, pts))


def test_a_pendencias_that_is_not_a_list_counts_as_no_points():
    for label, bad in (("number", 7), ("string", "um aviso")):
        with tempfile.TemporaryDirectory() as tmp:
            it = item("a1")
            it["pendencias"] = bad
            root = build_repo(tmp, [it])
            p = subprocess.run([sys.executable, str(CEPA_PLAN), "batch", "fila", "--json",
                                "--repo", str(root)], capture_output=True, text=True, env=ENV)
            check(f"{label}: batch has no traceback", p.returncode == 0
                  and "Traceback" not in p.stderr and "a1" in p.stdout, (p.returncode, p.stderr))
            p = subprocess.run([sys.executable, str(CEPA_PLAN), "show", "fila", "a1",
                                "--repo", str(root)], capture_output=True, text=True, env=ENV)
            check(f"{label}: show has no traceback", p.returncode == 0
                  and "Traceback" not in p.stderr, (p.returncode, p.stderr))
            rc, out = finish_blocked(root, "a1", "--owner-decision", D1)
            pts = items_of(root)["a1"].get("pendencias") or []
            check(f"{label}: finish --owner-decision has no traceback and records the point",
                  rc == 0 and "Traceback" not in out and [q.get("texto") for q in pts] == [D1],
                  (rc, out, pts))


def test_answer_on_a_blocked_item_with_a_pendencias_that_is_not_a_list():
    # `answer` reads the points twice (cmd_answer and owner_decision_points); each
    # must go through points_of, so a hand-edited shape counts as no points.
    for label, bad in (("number", 7), ("string", "x"), ("mapping", {"a": 1})):
        with tempfile.TemporaryDirectory() as tmp:
            root = build_repo(tmp, [item("a1")])
            rc, out = finish_blocked(root, "a1")
            plan = root / ".claude" / "programs" / "fila" / "plan.yaml"
            data = yaml.safe_load(plan.read_text())
            data["items"][0]["pendencias"] = bad
            plan.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
            rc, out = answer(root, "a1", "sim: aprovada")
            it = items_of(root)["a1"]
            check(f"answer with pendencias as {label}: exits 0, no traceback, back to pending",
                  rc == 0 and "Traceback" not in out and it["status"] == "pending", (rc, out, it))


def test_a_question_with_exactly_three_words_is_accepted():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        q = "Fecho o item?"
        rc, out = finish_blocked(root, "a1", "--owner-decision", q)
        pts = items_of(root)["a1"].get("pendencias") or []
        check("a question with exactly 3 words before the ? is accepted",
              rc == 0 and [p.get("texto") for p in pts] == [q], (rc, out, pts))


def test_pending_with_an_open_owner_point_from_before_is_refused():
    with tempfile.TemporaryDirectory() as tmp:
        it = item("a1")
        it["pendencias"] = [{"texto": D1, "aberta_em": "2026-12-20", "resolvida_em": None,
                             "do_dono": True}]
        root = build_repo(tmp, [it])
        before = plan_text(root)
        rc, out = finish(root, "a1", "--status", "pending", "--evidence", "voltei")
        check("pending is refused while an owner decision is open and un-asked",
              rc == 2 and "blocked" in out and plan_text(root) == before, (rc, out))
        rc, out = finish(root, "a1", "--status", "pending", "--evidence", "decidido",
                         "--resolve-open-point", "1")
        check("resolving the point in the same call lets it go back",
              rc == 0 and items_of(root)["a1"]["status"] == "pending", (rc, out))


def test_owner_decision_with_wait_for_a_real_item_is_refused_by_its_own_rule():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("b1")])
        before = plan_text(root)
        rc, out = finish(root, "a1", "--status", "pending", "--evidence", "espera",
                         "--wait-for", "b1", "--owner-decision", D1)
        check("real --wait-for id: refused with the owner-decision message",
              rc == 2 and "`--owner-decision` não combina com `--wait-for`" in out
              and "devolve o item à fila sem perguntar nada" in out, (rc, out))
        check("real --wait-for id: nothing recorded", plan_text(root) == before)


def test_answer_wait_for_keeps_the_item_blocked_while_a_decision_is_unasked():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("b1")])
        finish_blocked(root, "a1", "--owner-decision", D1)
        rc, out = answer(root, "a1", "espera o b1", "--wait-for", "b1")
        it = items_of(root)["a1"]
        check("answer --wait-for exits 0", rc == 0, out)
        check("answer --wait-for: the item stays blocked, not pending",
              it["status"] == "blocked", it)
        check("answer --wait-for: blocked_by records the awaited item",
              "b1" in [str(b) for b in it.get("blocked_by") or []], it)
        check("answer --wait-for: the decision was promoted to the question",
              (it.get("owner_question") or "").startswith(D1), it.get("owner_question"))
        check("answer --wait-for: the batch does not hand the item out",
              "a1" not in batch_ids(root), batch_ids(root))


def test_owner_decision_marks_an_existing_plain_point_as_the_owners():
    with tempfile.TemporaryDirectory() as tmp:
        it = item("a1")
        it["pendencias"] = [{"texto": D1, "aberta_em": "2026-12-20", "resolvida_em": None}]
        root = build_repo(tmp, [it])
        rc, out = finish_blocked(root, "a1", "--owner-decision", D1)
        pts = items_of(root)["a1"].get("pendencias") or []
        check("same text as a plain open point: finish exits 0 with one point, marked do_dono",
              rc == 0 and len(pts) == 1 and pts[0].get("do_dono") is True
              and not pts[0].get("resolvida_em"), (out, pts))
        p = subprocess.run([sys.executable, str(CEPA_PLAN), "show", "fila", "a1",
                            "--repo", str(root)], capture_output=True, text=True, env=ENV)
        check("show marks it as the owner's decision",
              f"(decisão do dono) {D1}" in flat(p.stdout), flat(p.stdout))


def test_show_marks_the_owner_decision():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        finish_blocked(root, "a1", "--owner-decision", D1, "--open-point", "aviso comum")
        p = subprocess.run([sys.executable, str(CEPA_PLAN), "show", "fila", "a1",
                            "--repo", str(root)], capture_output=True, text=True, env=ENV)
        text = flat(p.stdout)
        check("show marks the owner's decision and not the plain point",
              f"(decisão do dono) {D1}" in text and "aviso comum" in text
              and "(decisão do dono) aviso comum" not in text, text)


def test_decide_closing_says_the_item_still_has_a_decision_and_gives_one_command():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        two_decisions(root)
        env = dict(ENV, CEPA_RUN_COLOR="never", TERM="dumb")
        rc, out = on_tty([sys.executable, str(CEPA_UNTIL), "decide", "fila",
                          "--repo", str(root)], str(root), env=env, timeout=90,
                         inputs=[("[q] quit: ", "y"), ("Anything to add", "")])
        it = items_of(root)["a1"]
        text = flat(out)
        closing = text[text.lower().rfind("answered now"):]
        check("decide records the answer and the item stays blocked asking decision 1",
              rc == 0 and it["status"] == "blocked"
              and (it.get("owner_question") or "").startswith(D1), out[-1500:])
        check("the closing says the item still has a decision of the owner's",
              "still has" in closing and "decision" in closing, closing)
        check("the closing does not say the item went back to the queue",
              "effect: back to the queue" not in closing, closing)
        cmds = re.findall(r"cepa[ -]run (?:decide )?\S+(?: --for 2h)?", closing)
        check("the one command is the come-back one",
              cmds and cmds[-1] == "cepa run decide fila"
              and "--for 2h" not in closing, closing)


def test_decide_closing_with_something_runnable_keeps_one_command():
    with tempfile.TemporaryDirectory() as tmp:
        ya = item("ya", status="blocked")
        ya["evidence"] = "espera algo de fora"
        ya["owner_question"] = "O lote de faturamento já chegou?"
        ya["owner_summary"] = {"impede": "o lote não chegou", "se_sim": "o item volta",
                               "se_nao": "o item espera"}
        root = build_repo(tmp, [item("a1"), ya])
        two_decisions(root)
        env = dict(ENV, CEPA_RUN_COLOR="never", TERM="dumb")
        rc, out = on_tty([sys.executable, str(CEPA_UNTIL), "decide", "fila",
                          "--repo", str(root)], str(root), env=env, timeout=90,
                         inputs=[("[q] quit: ", "y"), ("Anything to add", ""),
                                 ("[q] quit: ", "y"), ("Anything to add", "")])
        text = flat(out)
        closing = text[text.lower().rfind("answered now"):]
        got = items_of(root)
        check("one item went back to the queue, the other stays blocked",
              rc == 0 and got["ya"]["status"] == "pending"
              and got["a1"]["status"] == "blocked", out[-1500:])
        check("the closing names the item that still has a decision and the run command",
              "still has another decision of yours" in closing
              and "cepa run fila --for 2h" in closing, closing)


def test_decide_closing_says_the_item_with_a_decision_is_not_back_in_the_queue():
    with tempfile.TemporaryDirectory() as tmp:
        ya = item("ya", status="blocked")
        ya["evidence"] = "espera algo de fora"
        ya["owner_question"] = "O lote de faturamento já chegou?"
        ya["owner_summary"] = {"impede": "o lote não chegou", "se_sim": "o item volta",
                               "se_nao": "o item espera"}
        root = build_repo(tmp, [item("a1"), ya])
        two_decisions(root)
        env = dict(ENV, CEPA_RUN_COLOR="never", TERM="dumb")
        rc, out = on_tty([sys.executable, str(CEPA_UNTIL), "decide", "fila",
                          "--repo", str(root)], str(root), env=env, timeout=90,
                         inputs=[("[q] quit: ", "y"), ("Anything to add", ""),
                                 ("[q] quit: ", "y"), ("Anything to add", "")])
        text = flat(out)
        closing = text[text.lower().rfind("answered now"):]
        check("the closing line says 1 item still has another decision waiting, "
              "not back in the queue, and the run below does not take it",
              "1 item still has another decision of yours waiting and is not back "
              "in the queue; the run below does not take it" in closing, closing)


def test_decide_all_closing_points_at_the_queue_that_keeps_an_item_with_a_decision():
    import test_cepa_until_all as al
    import test_cepa_until_decide_all as da
    with tempfile.TemporaryDirectory() as tmp:
        ya = item("a1")
        yb = item("b1", status="done")
        root, paths = al._repo(tmp, {"a": [ya], "b": [yb]})
        p = subprocess.run([sys.executable, str(CEPA_PLAN), "finish", "a", "a1",
                            "--repo", str(root), "--status", "blocked",
                            "--evidence", "o resto passou",
                            "--blocker", "a aprovação da imagem depende de você",
                            "--question", Q0, "--if-yes", "o trabalho segue",
                            "--if-no", "o trabalho espera", "--owner-decision", D1],
                           capture_output=True, text=True, env=ENV)
        check("setup: finish recorded the decision in queue a", p.returncode == 0,
              p.stdout + p.stderr)
        subprocess.run(["git", "add", "-A"], cwd=root, check=True)
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                        "commit", "-qm", "decision"], cwd=root, check=True)
        rc, out = da._decide_all_on_tty(tmp, root, [
            ("[w] I write the answer", "y"), ("Anything to add", "")])
        got = da._item_of(paths["a"], "a1")
        text = flat(out)
        closing = text[text.lower().rfind("answered now"):]
        check("decide --all: a1 stays blocked asking decision 1",
              rc == 0 and got["status"] == "blocked"
              and (got.get("owner_question") or "").startswith(D1), out[-1500:])
        cmds = re.findall(r"cepa[ -]run decide \S+", closing)
        check("the closing points at the queue that still holds the decision",
              cmds and cmds[-1] == "cepa run decide a", closing)


def decide_screen(root):
    """The plain `decide` card of the only waiting item, left with `q`."""
    env = dict(ENV, CEPA_RUN_COLOR="never", TERM="dumb")
    rc, out = on_tty([sys.executable, str(CEPA_UNTIL), "decide", "fila",
                      "--repo", str(root)], str(root), env=env, timeout=90,
                     inputs=[("[q] quit: ", "q")])
    return flat(out)


BACK = "goes back to the queue with your answer"
MORE = "the item has another decision of yours"


def test_legend_does_not_promise_the_queue_while_a_decision_is_unasked():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        two_decisions(root)
        screen = decide_screen(root)
        check("original question with two decisions un-asked: the y legend names them",
              Q0 in screen and MORE in screen, screen[-1200:])
        check("original question: no 'goes back to the queue' promise on the card",
              BACK not in screen, screen[-1200:])
        answer(root, "a1", "sim: aprovada")
        screen = decide_screen(root)
        check("promoted decision 1 (decision 2 still un-asked): the card is on decision 1",
              D1 in screen, screen[-1200:])
        check("promoted decision that is not the last: y legend names the next decision",
              MORE in screen and BACK not in screen, screen[-1200:])
        answer(root, "a1", "sim: pode fixar")
        screen = decide_screen(root)
        check("last decision: the card is on decision 2", D2 in screen, screen[-1200:])
        check("last decision: the sentence that it goes back to the queue is there",
              BACK in screen and MORE not in screen, screen[-1200:])


def test_a_plain_open_point_keeps_the_queue_sentence_on_the_card():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        finish_blocked(root, "a1", "--open-point", "aviso comum")
        screen = decide_screen(root)
        check("plain open point: y still goes back to the queue",
              BACK in screen and MORE not in screen, screen[-1200:])


def main():
    print("cepa-queue: decisão do dono em aberto vira pergunta antes de o item voltar\n")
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
