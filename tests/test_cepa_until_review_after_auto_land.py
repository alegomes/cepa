#!/usr/bin/env python3
"""The `.review.md` after `--auto-land` (BACKLOG: "O `.review.md` pede o merge que o
`--auto-land` já fez").

The analysis is written BEFORE the automatic merge, so it may ask the owner to land
a run the run itself then merged. The harness annotates the review after a successful
automatic merge (it does not regenerate it), before the records' commit.
"""

import importlib.machinery
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import (  # noqa: E402
    FAILURES, check, fake_claude, item, ledger_of, build_repo, run_until)
from test_cepa_until_run_branch import WORKS, VERIFY, git, plan_of  # noqa: E402
from test_cepa_until_land import state, with_origin  # noqa: E402

CEPA_RUN = Path(__file__).resolve().parent.parent / "common" / "bin" / "cepa-run"

REVIEW = (
    "# Run review\n\n"
    "**For you:** 1 decisions and 0 tasks.\n\n"
    "Land this run: `cepa-run land fila/RUN`.\n\n"
    "```json cepa-decisoes\n"
    '{"aterrissar": {"recomendo": "sim"}, "itens": [{"id": "a1", "pergunta": "Q?"}]}\n'
    "```\n")
# The analysis call must not run the item-marking body of WORKS.
BODY = ("if any('run-review' in a for a in ARGS):\n"
        f"    print({REVIEW!r})\n"
        "    sys.exit(0)\n" + WORKS)


def load():
    loader = importlib.machinery.SourceFileLoader("cepa_run_mod", str(CEPA_RUN))
    spec = importlib.util.spec_from_loader("cepa_run_mod", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    return m


def night(root, *extra, body=BODY, env=None):
    binv = fake_claude(root.parent, body)
    p, _ = run_until(root, binv, plan_of(root),
                     ["--for", "2h", "--verify", VERIFY, "--com-analise", *extra],
                     **({"extra_env": env} if env else {}))
    start = [e for e in ledger_of(root) if e["evento"] == "run_start"][0]
    reviews = sorted(root.glob(".claude/**/until/*.review.md"))
    text = reviews[0].read_text(encoding="utf-8") if reviews else ""
    return p, start, (reviews[0] if reviews else None), text


def test_auto_landed_review_carries_the_note():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        p, start, review, text = night(root, "--auto-land")
        out = p.stdout + p.stderr
        st = state(root)
        check("a run aterrissou", st.get("estado") == "aterrissado", out[-1500:])
        check("o .review.md existe", review is not None, out[-800:])
        land = st.get("aterrissagem") or {}
        check("a nota diz o destino", f"`{land.get('destino')}`" in text, text)
        check("...e o sha curto do merge", (land.get("merge") or "?")[:7] in text, text)
        check("...e diz que foi enviado", "pushed" in text and "not pushed" not in text,
              text)
        i_note, i_ask = text.find("--auto-land"), text.find("Land this run")
        check("a nota vem antes do pedido velho", 0 <= i_note < i_ask, text)
        check("...e depois do título", text.startswith("# Run review\n"), text)
        check("uma só linha **For you:**", text.count("**For you:**") == 1, text)
        m = load()
        check("review_pending ainda lê a frase",
              m.review_pending(review) == ("1 decisions and 0 tasks", 1),
              str(m.review_pending(review)))
        check("o bloco cepa-decisoes ainda parseia",
              "a1" in (m.analysis_decisions(text).get("itens") or {}), text)
        rel = str(review.relative_to(root))
        check("a revisão está commitada e limpa",
              git(root, "status", "--porcelain", "--", rel) == ""
              and "--auto-land" in git(root, "show", f"HEAD:{rel}"),
              git(root, "status", "--porcelain"))


def test_without_auto_land_the_review_is_untouched():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        p, start, review, text = night(root)
        check("sem a flag o .review.md fica como a análise o escreveu",
              review is not None and "--auto-land" not in text
              and "merged into" not in text, text or (p.stdout + p.stderr)[-800:])


def test_auto_land_that_does_not_merge_leaves_the_review_untouched():
    """`--auto-land` on, but the clone's branch moved during the run: no merge, so
    the review must not claim one. The fake `claude` commits on the clone while it
    works on the item (same simulation as test_cepa_until_auto_land)."""
    moved = (BODY + "\nimport subprocess as _sp\n"
             "_r = os.environ['FAKE_CLONE']\n"
             "open(os.path.join(_r, 'andou.txt'), 'w').write('x')\n"
             "_sp.run(['git', 'add', 'andou.txt'], cwd=_r)\n"
             "_sp.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit',"
             " '-qm', 'main andou'], cwd=_r)\n")
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        p, start, review, text = night(root, "--auto-land", body=moved,
                                       env={"FAKE_CLONE": str(root)})
        out = p.stdout + p.stderr
        check("a run não aterrissou", state(root).get("estado") == "esperando-dono",
              out[-1500:])
        check("...e a tela diz por quê", "not merged" in out, out[-1500:])
        # The analysis stays as written and gets no landing note. The run's own
        # `## After this analysis` section (fim-da-run-legivel-sem-print) follows it.
        check("o .review.md fica igual ao que a análise escreveu",
              review is not None and text.strip().startswith(REVIEW.strip())
              and "Already landed" not in text and "merged this run into" not in text,
              text)


def test_note_unit_idempotent_missing_file_and_not_pushed():
    m = load()
    with tempfile.TemporaryDirectory() as tmp:
        missing = Path(tmp) / "x.review.md"
        m.note_auto_landed(missing, "main", "abcdef1234567", True)
        check("sem .review.md nada é criado", not missing.exists())
        review = Path(tmp) / "r.review.md"
        review.write_text("# T\n\nbody\n", encoding="utf-8")
        m.note_auto_landed(review, "main", "abcdef1234567", False)
        once = review.read_text(encoding="utf-8")
        m.note_auto_landed(review, "main", "abcdef1234567", False)
        check("idempotente", review.read_text(encoding="utf-8") == once, once)
        check("sem push não afirma push", "not pushed" in once
              and "abcdef1" in once and "abcdef12" not in once, once)
        check("depois do título", once.startswith("# T\n"), once)
        bare = Path(tmp) / "b.review.md"
        bare.write_text("no heading\n", encoding="utf-8")
        m.note_auto_landed(bare, "main", "abcdef1234567", True)
        t = bare.read_text(encoding="utf-8")
        check("sem título a nota fica no topo e diz pushed",
              "--auto-land" in t.splitlines()[0] + t.splitlines()[1]
              and "and pushed" in t and t.rstrip().endswith("no heading"), t)
        m.note_auto_landed(Path(tmp), "main", "abc", True)  # a directory: no raise


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"\n{name}")
            fn()
    sys.exit(1 if FAILURES else 0)
