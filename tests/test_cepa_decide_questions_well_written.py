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
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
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
