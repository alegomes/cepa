#!/usr/bin/env python3
"""perguntas-do-painel-mal-escritas: the questions of the `cepa run decide` panel.

D1: the pre-condition route's fallback question is Brazilian Portuguese and built
    from the pre-condition text (never the fixed English "Does this exist now?").
D2: when the written question carries its own "Recomendo sim|não" and the analysis
    says the opposite, the card does not print the analysis recommendation and the
    menu's "(recommended)" mark follows the question.
D3: the prompts that make the reader write questions tell it to name the thing.

Run with `python3 tests/test_cepa_decide_questions_well_written.py`.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_cepa_until as base  # noqa: E402
import test_cepa_until_all as al  # noqa: E402
import test_cepa_until_decide as dec  # noqa: E402

check = dec.check
FAILURES = dec.FAILURES

SHORT_TEXT = "Falta o token de acesso do ambiente de homologação."
LONG_TEXT = ("Falta " + " ".join(["a credencial do serviço externo de homologação"] * 6)
             + ".")


def _reader(tmp, texto):
    """A reader that finds a pre-condition whose own question `finish` refuses."""
    script = Path(tmp) / "leitor-q.py"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "it = json.load(sys.stdin)\n"
        "if it['id'] != 'x1':\n"
        "    print(json.dumps({'tipo': None}))\n"
        "else:\n"
        "    print(json.dumps({'tipo': 'pre-condicao',\n"
        f"        'texto': {texto!r},\n"
        "        'pergunta': ' '.join(['Você já providenciou o token de acesso']*10) + '?'}))\n")
    script.chmod(0o755)
    return str(script)


def _launch(texto):
    with tempfile.TemporaryDirectory() as tmp:
        return dec._pre_read_launch("null", leitor=_reader(tmp, texto))


def test_d1_fallback_question_is_built_from_the_precondition_text():
    out, events, items, calls = _launch(SHORT_TEXT)
    q = str(items["x1"].get("owner_question"))
    check("d1: the route opened", "token" in str(items["x1"].get("human_pending")),
          str(items["x1"]))
    check("d1: the fallback names the pre-condition",
          "token de acesso do ambiente de homologação" in q, q)
    check("d1: the fixed English string is gone", q != "Does this exist now?", q)
    check("d1: it is Portuguese and a question", q.startswith("Isto já está resolvido")
          and q.endswith("?") and ".?" not in q, q)


def test_d1_last_resort_question_when_the_text_is_too_long():
    out, events, items, calls = _launch(LONG_TEXT)
    q = str(items["x1"].get("owner_question"))
    check("d1 last resort: the route opened", items["x1"].get("route_kind") ==
          "external-block", str(items["x1"]))
    check("d1 last resort: not the English string", q != "Does this exist now?", q)
    check("d1 last resort: points to the route text on the card",
          "Blocked outside" in q and q.endswith("?"), q)


def test_d2_question_recommending_no_beats_analysis_yes():
    m = dec.load_module()
    ad = [{"id": "W-1", "title": "t", "reason": "human_pending",
           "question": "Mantenho o reenvio? Recomendo não: duplica o envio.",
           "human_pending": "rodar no cofre", "evidence": ""}]
    analysis = {"itens": {"W-1": {"recomendo": "sim", "porque": "build verde"}}}
    prompts, screen = [], []

    def question_text(p_):
        prompts.append(p_)
        return ""
    m.decide(Path("/nao/existe"), "fila", "run1", {}, ad, analysis,
             question=question_text, output=screen.append,
             answer=lambda i, t, keep=False: (0, "ok"))
    text = "\n".join(screen)
    check("d2: no 'Recommend yes' line next to a question that says no",
          "Recommend yes" not in text, text)
    check("d2: the menu marks n as recommended",
          any("[n] no (recommended)" in p_ for p_ in prompts)
          and not any("[y] yes (recommended)" in p_ for p_ in prompts), str(prompts))


def test_d2_agreeing_recommendation_still_shows_the_line():
    m = dec.load_module()
    ad = [{"id": "W-1", "title": "t", "reason": "human_pending",
           "question": "Mantenho o reenvio? Recomendo sim: evita retrabalho.",
           "human_pending": "rodar no cofre", "evidence": ""}]
    analysis = {"itens": {"W-1": {"recomendo": "sim", "porque": "build verde"}}}
    prompts, screen = [], []

    def question_text(p_):
        prompts.append(p_)
        return ""
    m.decide(Path("/nao/existe"), "fila", "run1", {}, ad, analysis,
             question=question_text, output=screen.append,
             answer=lambda i, t, keep=False: (0, "ok"))
    text = "\n".join(screen)
    check("d2 agree: the analysis line stays", "Recommend yes: build verde" in text, text)
    check("d2 agree: y is recommended",
          any("[y] yes (recommended)" in p_ for p_ in prompts), str(prompts))


def test_d3_reader_prompts_tell_it_to_name_the_thing():
    m = dec.load_module()
    for name in ("READER_PROMPT", "ROUTE_READER_PROMPT", "UNCLEAR_READER_PROMPT"):
        prompt = getattr(m, name)
        check(f"d3: {name} asks for the proper name of the system",
              "proper name" in prompt, name)
        check(f"d3: {name} asks who provides what is missing",
              "who provides" in prompt, name)
        check(f"d3: {name} asks where to record local configuration",
              "where to record" in prompt, name)
        check(f"d3: {name} forbids presupposing what the owner has not seen",
              "has not seen" in prompt, name)


JARGON_TEXT = "Falta o arquivo `config.yaml` do ambiente de homologação."


def test_d1_last_resort_when_the_text_carries_jargon():
    out, events, items, calls = _launch(JARGON_TEXT)
    q = str(items["x1"].get("owner_question"))
    check("d1 jargon: the route opened", items["x1"].get("route_kind") == "external-block",
          str(items["x1"]))
    check("d1 jargon: the last resort is recorded, with no backtick",
          "Blocked outside" in q and "`" not in q and q.endswith("?"), q)


def _decide_one(analysis, question, extra=None):
    m = dec.load_module()
    ad = [{"id": "W-1", "title": "t", "reason": "human_pending", "question": question,
           "human_pending": "rodar no cofre", "evidence": ""}]
    prompts, screen = [], []

    def question_text(p_):
        prompts.append(p_)
        return ""
    m.decide(Path("/nao/existe"), "fila", "run1", {}, ad, analysis,
             question=question_text, output=screen.append,
             answer=lambda i, t, keep=False: (0, "ok"))
    return "\n".join(screen), prompts


def test_d2_only_the_question_recommends():
    text, prompts = _decide_one({}, "Mantenho? Recomendo não: duplica.")
    check("d2 only question: n is recommended",
          any("[n] no (recommended)" in p_ for p_ in prompts), str(prompts))
    check("d2 only question: no analysis line", "Recommend " not in text, text)


def test_d2_only_the_analysis_recommends():
    text, prompts = _decide_one(
        {"itens": {"W-1": {"recomendo": "não", "porque": "duplica"}}}, "Mantenho?")
    check("d2 only analysis: the line shows", "Recommend no: duplica" in text, text)
    check("d2 only analysis: n is recommended",
          any("[n] no (recommended)" in p_ for p_ in prompts), str(prompts))


def _blocked(ident, question, kind="external-block"):
    it = base.item(ident, human_pending=f"route of {ident}")
    it["route_kind"] = kind
    it["owner_question"] = question
    return it


def _cli_decide(root, target):
    p = subprocess.run([sys.executable, str(al.CEPA_UNTIL), "decide", target,
                        "--repo", str(root)], capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, timeout=120)
    return p.returncode, p.stdout + p.stderr


def test_d2_cli_run_decide_without_a_terminal_does_not_recommend_against_the_question():
    run = "2026-12-20-1019"
    q = "Mantenho o reenvio? Recomendo não: duplica o envio."
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = al._repo(tmp, {"fila": [_blocked("a1", q)]})
        m = dec.load_module()
        folder = m.until_dir(root, "fila")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{run}.estado.json").write_text(json.dumps(
            {"run": run, "fila": "fila", "estado": "concluido",
             "itens": [{"id": "a1", "status": "blocked"}]}), encoding="utf-8")
        block = json.dumps({"itens": [{"id": "a1", "recomendo": "sim",
                                       "porque": "build verde"}]})
        (folder / f"{run}.review.md").write_text(
            f"texto\n```json cepa-decisoes\n{block}\n```\n", encoding="utf-8")
        rc, out = _cli_decide(root, f"fila/{run}")
    check("d2 cli: exits 0 and lists the written question", rc == 0 and q in out, out)
    check("d2 cli: no 'Recommend yes' and no 'recommended' mark",
          "Recommend yes" not in out and "(recommended)" not in out, out)


# --- grouping on the closing question (BACKLOG type 2) --------------------------------

PRE3 = "O código do menu não chegou da outra máquina. "
PRE4 = "O código do menu ainda não chegou da outra máquina. "
CLOSE = "Refaço o menu aqui do zero? "
Q3 = PRE3 + CLOSE + "Recomendo sim: três itens já travaram esperando por ele."
Q4 = PRE4 + CLOSE + "Recomendo sim: quatro itens já travaram esperando por ele."


def _member(queue, ident, question, kind="external-block", delivered=False):
    ad = {"id": ident, "title": f"title {ident}", "reason": "pos-entrega" if delivered
          else "human_pending", "question": question, "human_pending": f"route {ident}",
          "route_kind": kind, "evidence": ""}
    return {"queue": queue, "ad": ad, "d": {}, "label": f"{queue}/{ident}", "bare": ident}


def _group(members):
    m = dec.load_module()
    with tempfile.TemporaryDirectory() as tmp:
        groups, singles = m.group_owner_items(Path(tmp), members)
    return m, groups, singles


def test_closing_question_groups_items_worded_differently():
    m, groups, singles = _group([_member("fila", "a1", Q3), _member("fila", "a2", Q4),
                                 _member("fila", "a3", "Outra pergunta aqui? Recomendo sim: x.")])
    check("closing: the two texts are one group", len(groups) == 1
          and [x["bare"] for x in groups[0]["members"]] == ["a1", "a2"], str(groups))
    check("closing: the third item stays single", [x["bare"] for x in singles] == ["a3"],
          str(singles))
    check("closing: the group text is the closing question, original casing",
          groups and groups[0].get("text") == "Refaço o menu aqui do zero?"
          and groups[0].get("worded_differently") is True, str(groups))
    listing = m.group_as_text(groups[0], False) if groups else ""
    check("closing: the listing says they word it differently",
          "worded differently" in listing, listing)


def test_closing_question_does_not_cross_queues_or_route_kinds():
    _, g1, s1 = _group([_member("fila1", "a1", Q3), _member("fila2", "a2", Q4)])
    check("closing: different queues are not grouped", not g1 and len(s1) == 2, str(g1))
    _, g2, s2 = _group([_member("fila", "a1", Q3), _member("fila", "a2", Q4, kind="owner-task")])
    check("closing: different route kinds are not grouped", not g2 and len(s2) == 2, str(g2))
    _, g3, s3 = _group([_member("fila", "a1", "Sem pergunta de fechamento. Recomendo sim: x"),
                        _member("fila", "a2", "Sem pergunta de fechamento. Recomendo sim: y")])
    check("closing: no sentence ending in ? means no group by this pass",
          not g3 and len(s3) == 2, str(g3))


def test_closing_question_needs_the_text_to_end_with_the_question():
    _, g, s_ = _group([_member("fila", "a1", "Refaço o menu? (a1)"),
                       _member("fila", "a2", "Refaço o menu? (a2)")])
    check("closing: an id after the question keeps the items apart",
          not g and len(s_) == 2, str(g))


def test_closing_question_card_warns_and_menu_is_the_group_menu():
    m = dec.load_module()
    ads = [_member("fila", "a1", Q3)["ad"], _member("fila", "a2", Q4)["ad"]]
    prompts, screen = [], []

    def question_text(p_):
        prompts.append(p_)
        return "q"
    with tempfile.TemporaryDirectory() as tmp:
        m.decide(Path(tmp), "fila", "run1", {}, ads, {}, question=question_text,
                 output=screen.append, answer=lambda i, t, keep=False: (0, "ok"))
    text = "\n".join(screen)
    check("closing card: one card for the two items", "2 share this question" in text, text)
    check("closing card: the warning says they word it differently and `o` shows each",
          "worded differently" in text and "`o` shows each" in text, text)
    check("closing card: a is recommended (both recommend yes)",
          any("[a]" in p_ for p_ in prompts), str(prompts))


def test_closing_question_cli_listing_shows_one_entry():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = al._repo(tmp, {"fila": [_blocked("a1", Q3), _blocked("a2", Q4)]})
        rc, out = _cli_decide(root, "fila")
    check("closing cli: exits 0", rc == 0, out)
    check("closing cli: one 'N items, same question' entry",
          "2 items, same question (a1, a2)" in out and "- a1 (" not in out, out)
    check("closing cli: the entry says they word it differently",
          "worded differently" in out, out)


# --- survivors of the proof gate (S1, S2, S3) and the card on a real terminal ---------

def test_s1_closing_questions_differing_only_in_case_are_one_group():
    upper = PRE3 + "Refaço o menu aqui do zero? Recomendo sim: x."
    lower = PRE4 + "refaço o menu aqui do zero? Recomendo sim: y."
    _, groups, singles = _group([_member("fila", "a1", upper), _member("fila", "a2", lower)])
    check("s1: one group with both, no single", len(groups) == 1 and not singles
          and [x["bare"] for x in groups[0]["members"]] == ["a1", "a2"],
          str((groups, singles)))


def _delivered_pair():
    return [_member("fila", "a1", Q3, delivered=True), _member("fila", "a2", Q4, delivered=True)]


def test_s2_delivered_group_is_flagged_delivered_and_its_card_has_no_wait_key():
    m, groups, _ = _group(_delivered_pair())
    check("s2: the two delivered items form one group flagged delivered",
          len(groups) == 1 and groups[0]["delivered"] is True, str(groups))
    for delivered, members in ((True, _delivered_pair()),
                               (False, [_member("fila", "a1", Q3), _member("fila", "a2", Q4)])):
        prompts, screen = [], []

        def question_text(p_):
            prompts.append(p_)
            return "q"
        with tempfile.TemporaryDirectory() as tmp:
            m.decide(Path(tmp), "fila", "run1", {}, [x["ad"] for x in members], {},
                     question=question_text, output=screen.append,
                     answer=lambda i, t, keep=False: (0, "ok"),
                     wait_item=lambda label, text, target: (0, "ok"))
        text = "\n".join(screen)
        offers_wait = any("[i]" in p_ for p_ in prompts)
        if delivered:
            check("s2: delivered card: no [i] option", not offers_wait, str(prompts))
            check("s2: delivered card: the delivered legend",
                  "the task closes; the delivered work stays as it is" in text, text)
        else:
            check("s2: control, not delivered: [i] is offered with a wait callback",
                  offers_wait, str(prompts))
            check("s2: control, not delivered: the item legend",
                  "the item goes back to the queue with your answer" in text, text)


def test_s2_delivered_and_not_delivered_with_the_same_closing_question_stay_apart():
    _, groups, singles = _group([_member("fila", "a1", Q3, delivered=True),
                                 _member("fila", "a2", Q4)])
    check("s2: delivered and not delivered are not grouped", not groups and len(singles) == 2,
          str(groups))


def test_s2_an_item_in_an_equal_text_group_is_not_taken_by_the_closing_pass():
    # a1 and a2 carry the very same text (equal-text pass); a3 only shares the closing
    # question with them. a3 must stay single: a1/a2 are already grouped.
    _, groups, singles = _group([_member("fila", "a1", Q3), _member("fila", "a2", Q3),
                                 _member("fila", "a3", Q4)])
    check("s2: one group, a1 and a2", len(groups) == 1
          and [x["bare"] for x in groups[0]["members"]] == ["a1", "a2"], str(groups))
    check("s2: the equal-text group is not 'worded differently'",
          not groups[0].get("worded_differently"), str(groups))
    check("s2: a3 stays single", [x["bare"] for x in singles] == ["a3"], str(singles))


def test_s3_empty_precondition_text_goes_straight_to_the_last_resort_question():
    # The reader's parser keeps a text of "." (non-empty), which the route reduces to
    # "" after stripping punctuation: reachable through the real launch.
    out, events, items, calls = _launch(".")
    q = str(items["x1"].get("owner_question"))
    check("s3: the route opened", items["x1"].get("route_kind") == "external-block",
          str(items["x1"]))
    check("s3: the last resort is recorded", "Blocked outside" in q and q.endswith("?"), q)
    check("s3: nothing is recorded as an empty 'Isto já está resolvido: ?'",
          "Isto já está resolvido" not in q, q)


def _decide_on_a_terminal(analysis_says, question):
    run = "2026-12-20-1019"
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = al._repo(tmp, {"fila": [_blocked("a1", question)]})
        m = dec.load_module()
        folder = m.until_dir(root, "fila")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{run}.estado.json").write_text(json.dumps(
            {"run": run, "fila": "fila", "estado": "concluido",
             "itens": [{"id": "a1", "status": "blocked"}]}), encoding="utf-8")
        block = json.dumps({"itens": [{"id": "a1", "recomendo": analysis_says,
                                       "porque": "build verde"}]})
        (folder / f"{run}.review.md").write_text(
            f"texto\n```json cepa-decisoes\n{block}\n```\n", encoding="utf-8")
        return dec.on_tty([sys.executable, str(al.CEPA_UNTIL), "decide",
                           f"fila/{run}", "--repo", str(root)], str(root),
                          inputs=[(dec.AT_THE_PROMPT, "q")], timeout=90)


def test_pty_card_follows_the_question_when_the_analysis_says_the_opposite():
    rc, out = _decide_on_a_terminal(
        "sim", "Mantenho o reenvio? Recomendo não: duplica o envio.")
    check("pty disagree: the card was shown", "Mantenho o reenvio?" in out, out[-1500:])
    check("pty disagree: no 'Recommend yes' line", "Recommend yes" not in out, out[-1500:])
    check("pty disagree: the menu marks n", "[n] no (recommended)" in out, out[-1500:])
    check("pty disagree: y is not marked", "[y] yes (recommended)" not in out, out[-1500:])


def test_pty_card_shows_the_analysis_line_when_the_question_agrees():
    rc, out = _decide_on_a_terminal(
        "sim", "Mantenho o reenvio? Recomendo sim: evita retrabalho.")
    check("pty agree: the card was shown", "Mantenho o reenvio?" in out, out[-1500:])
    check("pty agree: the 'Recommend yes' line shows", "Recommend yes" in out, out[-1500:])
    check("pty agree: the menu marks y", "[y] yes (recommended)" in out, out[-1500:])


def main():
    print("perguntas do painel bem escritas\n")
    for given_name, fn in sorted(globals().items()):
        if given_name.startswith("test_") and callable(fn):
            print(f"{given_name}:")
            fn()
    print()
    if FAILURES:
        print(f"✗ {len(FAILURES)} falha(s): {', '.join(FAILURES)}")
        return 1
    print("✓ tudo verde")
    return 0


if __name__ == "__main__":
    sys.exit(main())
