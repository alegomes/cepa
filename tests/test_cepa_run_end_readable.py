#!/usr/bin/env python3
"""The end of a run reads without a screenshot (feedback fb-20261123-1, item
`fim-da-run-legivel-sem-print` of the `cepa` queue).

The owner sent a print of the end of a run to a model at every run, to learn what
to do. Contract:

  - the `Next` panel never cuts what waits for the owner: the whole question, what
    each answer does when the item recorded it, and the command for THAT item in
    its installed form (`cepa queue answer <queue> <id> --answer "sim"`), on a
    terminal narrower than the question, boxed or plain, no line wider than the
    terminal; the other panels keep cutting;
  - the `<run>.review.md` cites installed commands (`cepa queue ...`), never
    `python3 <path>/common/bin/cepa-queue ...`, written mechanically by `analyze_run`;
  - `/common:run-review` tells the analyst the four things the code cannot check:
    commands for the owner in installed form, questions written whole, the
    run's own commit of the records, and a defect already registered.

Run with `python3 tests/test_cepa_run_end_readable.py`.
"""

import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import (  # noqa: E402
    FAILURES, check, fake_claude, item, build_repo, run_until)
from test_cepa_until_run_branch import WORKS, plan_of  # noqa: E402
from test_cepa_until_decide import load_module  # noqa: E402

ANSI = re.compile(r"\x1b\[[0-9;]*m")
RUN_REVIEW = Path(__file__).resolve().parents[1] / "common" / "commands" / "run-review.md"

QUESTION = ("Do I put the billing export behind the new feature flag now, so the "
            "finance team can try it on the staging tenant before the end of the "
            "month, or do I wait for the contract with the payment provider to be "
            "signed?")
SE_SIM = ("the export goes behind the flag on staging and finance starts testing "
          "this week, with the old export untouched on production")
SE_NAO = ("the export stays unreleased until the provider contract is signed, and "
          "finance keeps the manual spreadsheet for now")

WAITS = (
    "ident = primeiro_pendente()\n"
    "marca(ident, status='blocked', evidence='waits for the owner',\n"
    f"      human_pending='decide the flag', owner_question={QUESTION!r},\n"
    f"      owner_summary={{'se_sim': {SE_SIM!r}, 'se_nao': {SE_NAO!r}}})\n")


def squash(text):
    """Collapse what the layout adds: box borders and every run of blanks."""
    return " ".join(text.replace("│", " ").split())


def logical_lines(text):
    """The lines as a shell reads them when pasted: borders and indentation off,
    and a line ending in a backslash joined to the next one."""
    out, pending = [], ""
    for raw in text.splitlines():
        line = " ".join(raw.replace("│", " ").split())
        if line.endswith("\\"):
            pending += line[:-1]
            continue
        out.append(pending + line)
        pending = ""
    if pending:
        out.append(pending)
    return [" ".join(l.split()) for l in out]


def pasteable(text, command):
    """`command` comes out whole on one line the shell reads (alone on the line, or
    after its label), and no line carries only a piece of it without a
    continuation mark: pasting half of the "no" command would send the item back
    to the queue."""
    return any(l == command or l.endswith(" " + command) for l in logical_lines(text))


def waiting_run(tmp, columns, color=False):
    root = build_repo(tmp, [item("a1")])
    binv = fake_claude(tmp, WAITS)
    env = {"COLUMNS": str(columns)}
    if color:
        env["CEPA_RUN_COLOR"] = "sempre"
    p, _ = run_until(root, binv, plan_of(root), ["--for", "2h", "--no-analysis"],
                     extra_env=env)
    out = ANSI.sub("", p.stdout + p.stderr)
    nxt = out[out.find("Next"):].split("\nWhat happened:")[0]
    # The dim line with the paths closes the report; it is cut on purpose.
    nxt = "\n".join(l for l in nxt.splitlines()
                    if not l.lstrip().startswith(("record", "analysis")))
    return p, out, nxt


def check_next_is_whole(label, columns, color):
    with tempfile.TemporaryDirectory() as tmp:
        p, out, nxt = waiting_run(tmp, columns, color)
        flat = squash(nxt)
        check(f"{label}: a run termina", p.returncode == 0, out[-1500:])
        check(f"{label}: o painel Next existe", "Next" in out, out[-1500:])
        check(f"{label}: a pergunta tem mais colunas que o terminal",
              len(QUESTION) > columns)
        check(f"{label}: o Next traz a pergunta inteira", squash(QUESTION) in flat, nxt)
        check(f"{label}: e o que cada resposta faz, inteiro",
              squash(SE_SIM) in flat and squash(SE_NAO) in flat, nxt)
        check(f"{label}: nada do Next é cortado com reticências", "…" not in nxt, nxt)
        wide = [l for l in nxt.splitlines() if len(l) > columns]
        check(f"{label}: nenhuma linha do Next passa de {columns} colunas", not wide,
              "\n".join(wide[:4]))
        # Not against `flat`: a command wider than the terminal continues with a
        # trailing backslash, and what counts is the line the shell reads.
        check(f"{label}: o comando do item, na forma instalada, com sim e não, "
              "cada um inteiro numa linha que o shell lê",
              pasteable(nxt, 'cepa queue answer fila a1 --answer "sim"')
              and pasteable(nxt, 'cepa queue answer fila a1 --answer "não" --keep'), nxt)
        check(f"{label}: nada de python3 nem caminho de script", "python3" not in nxt
              and "common/bin" not in nxt, nxt)
        check(f"{label}: diz que é um passo, sim ou não", "yes or no" in flat, nxt)
        check(f"{label}: o decide de todas continua", "cepa run decide fila/" in flat, nxt)
        if color:
            check(f"{label}: é o cartão com borda", "│ " in nxt and "└─" in nxt
                  and "┌─ Next" in out, nxt)


def test_next_panel_shows_the_whole_question_on_a_narrow_plain_terminal():
    check_next_is_whole("80 colunas, texto", 80, False)


def test_next_panel_shows_the_whole_question_in_the_boxed_card():
    check_next_is_whole("80 colunas, cartão", 80, True)


def test_next_panel_at_60_columns_still_fits():
    check_next_is_whole("60 colunas, texto", 60, False)


def test_next_without_recorded_effects_still_gives_both_commands():
    m = load_module()
    from pathlib import Path as P
    report = {"deferred": [{"id": "a2", "reason": "human_pending", "question": "Libero?"}]}
    rows = m.next_rows(P("/nao/existe"), "fila", "r1", {"estado": "encerrado"},
                       "/nao/existe", report)
    lines = ["".join(sg[1] for sg in r) for r in rows]
    check("sem se_sim/se_nao: o comando de sim e o de não, cada um no seu item",
          any('cepa queue answer fila a2 --answer "sim"' in l for l in lines)
          and any('cepa queue answer fila a2 --answer "não" --keep' in l for l in lines),
          "\n".join(lines))


def test_all_run_item_is_answered_in_its_own_queue():
    m = load_module()
    from pathlib import Path as P
    report = {"deferred": [{"id": "outra/b7", "fila": "outra", "reason": "human_pending",
                            "question": "Libero?"}]}
    rows = m.next_rows(P("/nao/existe"), "all", "r1", {"estado": "encerrado"},
                       "/nao/existe", report)
    lines = ["".join(sg[1] for sg in r) for r in rows]
    check("run de todas as filas: o comando usa a fila do item e o id sem prefixo",
          any('cepa queue answer outra b7 --answer "sim"' in l for l in lines)
          and not any("answer all " in l or "outra/b7 --answer" in l for l in lines),
          "\n".join(lines))


def test_a_command_is_never_split_from_its_flags():
    """Found in review: at 80 columns, with this item's own id, `--keep` went
    alone to a second line; the first line, pasted, returns the item to the queue."""
    m = load_module()
    from pathlib import Path as P
    ident = "fim-da-run-legivel-sem-print"
    report = {"deferred": [{"id": ident, "reason": "human_pending",
                            "question": "Libero?"}]}
    rows = m.next_rows(P("/nao/existe"), "cepa", "2026-12-01-1625",
                       {"estado": "encerrado"}, "/nao/existe", report)
    yes = f'cepa queue answer cepa {ident} --answer "sim"'
    no = f'cepa queue answer cepa {ident} --answer "não" --keep'
    for room in (117, 77, 57, 40):
        lines = ["".join(t for _c, t in ln) for r in rows for ln in m.wrap_row(r, room)]
        text = "\n".join(lines)
        check(f"{room} colunas: o comando do sim e o do não saem inteiros",
              pasteable(text, yes) and pasteable(text, no), text)
        check(f"{room} colunas: e o `decide` também",
              any("cepa run decide cepa/2026-12-01-1625" in l
                  for l in logical_lines(text)), text)
        if room >= 57:
            # At 40 the id alone (28 columns) plus the indent and the mark does not
            # fit: a piece of a command is never broken, so that line passes.
            check(f"{room} colunas: nenhuma linha passa da largura",
                  all(len(l) <= room for l in lines), text)
        if room >= 117:
            check(f"{room} colunas: cabe, então é uma linha só, sem continuação",
                  any(l.strip().endswith(no) for l in lines)
                  and not any(l.rstrip().endswith("\\") for l in lines), text)
    land = [("negrito", "1. "), ("negrito", "merge into `main`"), (None, ": "),
            ("ciano", "cepa run land cepa/2026-12-01-1625-abcdef --yes", m.COMMAND)]
    lines = ["".join(t for _c, t in ln) for ln in m.wrap_row(land, 50)]
    check("o comando do merge que não cabe ao lado do rótulo desce inteiro",
          any(l.strip() == "cepa run land cepa/2026-12-01-1625-abcdef --yes"
              for l in lines) and all(len(l) <= 50 for l in lines), "\n".join(lines))


def test_wrapped_rows_never_pass_the_width_and_keep_every_word():
    m = load_module()
    text = "word " * 60 + "x" * 130
    rows = m.wrap_row([(None, "   "), ("negrito", "a1: "), ("cinza", text, True)], 40)
    lines = ["".join(t for _c, t in r) for r in rows]
    check("nenhuma linha passa de 40 colunas", all(len(l) <= 40 for l in lines),
          "\n".join(lines))
    check("a continuação fica alinhada sob o texto (recuo de 7)",
          all(l.startswith(" " * 7) for l in lines[1:]), "\n".join(lines))
    check("nenhuma palavra se perde", squash(" ".join(lines)).replace(" ", "")
          == ("a1: " + text).replace(" ", ""), "\n".join(lines))


def test_every_owner_item_is_spelled_out_not_only_the_first_five():
    m = load_module()
    from pathlib import Path as P
    report = {"deferred": [{"id": f"q{n}", "reason": "human_pending",
                            "question": f"Pergunta {n}?"} for n in range(1, 9)]}
    rows = m.next_rows(P("/nao/existe"), "fila", "r1", {"estado": "encerrado"},
                       "/nao/existe", report)
    lines = ["".join(sg[1] for sg in r) for r in rows]
    check("as oito perguntas saem por extenso, cada uma com seu comando",
          all(f"   q{n}: Pergunta {n}?" in lines
              and any(f'cepa queue answer fila q{n} --answer "sim"' in l for l in lines)
              for n in range(1, 9)), "\n".join(lines))
    check("nenhuma fica só contada (`... and N more`)",
          not any("more, all in" in l for l in lines), "\n".join(lines))


def test_item_without_a_recorded_question_is_not_abbreviated():
    """Without a question the panel used the evidence summary, which abbreviates
    with `[...]` above 600 characters: a cut by another name."""
    m = load_module()
    from pathlib import Path as P
    evidence = "the realm refuses the token and nobody answered the ticket " * 20
    report = {"deferred": [{"id": "a3", "reason": "blocked-before",
                            "evidence": evidence}]}
    rows = m.next_rows(P("/nao/existe"), "fila", "r1", {"estado": "encerrado"},
                       "/nao/existe", report)
    text = "\n".join("".join(t for _c, t in ln) for r in rows
                     for ln in m.wrap_row(r, 77))
    check("a evidência tem mais de 600 caracteres", len(evidence) > 600)
    check("o relato do agente sai inteiro na tela, sem o dono ir buscar",
          squash(evidence) in squash(text), text)
    short = {"deferred": [{"id": "a4", "reason": "blocked-before",
                           "evidence": "the realm refuses the token"}]}
    short_text = "\n".join(
        "".join(t for _c, t in ln)
        for r in m.next_rows(P("/nao/existe"), "fila", "r1", {"estado": "encerrado"},
                             "/nao/existe", short) for ln in m.wrap_row(r, 77))
    check("um relato curto também aparece, com seu rótulo",
          "what the agent recorded: the realm refuses the token" in squash(short_text),
          short_text)
    stops = {"deferred": [{"id": "a5", "reason": "blocked-before",
                           "evidence": "technical account, with a branch name",
                           "owner_summary": {
                               "impede": "the identity team has not answered the ticket"}}]}
    stops_text = "\n".join(
        "".join(t for _c, t in ln)
        for r in m.next_rows(P("/nao/existe"), "fila", "r1", {"estado": "encerrado"},
                             "/nao/existe", stops) for ln in m.wrap_row(r, 77))
    check("com o motivo leigo gravado, é ele que aparece (`what stops it`), e não "
          "o relato técnico",
          "what stops it: the identity team has not answered the ticket"
          in squash(stops_text) and "technical account" not in stops_text
          and pasteable(stops_text, "cepa queue show fila a5"), stops_text)
    check("nada abreviado: nem `[...]` nem reticências",
          "[...]" not in text and "…" not in text, text)
    check("a pergunta é a que o `decide` faz para um item sem pergunta",
          "Unblock the item and send it back to the queue?" in text, text)
    check("diz que o agente não gravou pergunta e dá o comando que mostra o relato inteiro",
          "recorded no question" in text
          and pasteable(text, "cepa queue show fila a3"), text)
    check("os comandos de sim e de não continuam lá",
          pasteable(text, 'cepa queue answer fila a3 --answer "sim"')
          and pasteable(text, 'cepa queue answer fila a3 --answer "não" --keep'), text)


# ── a run with the analysis, end to end ─────────────────────────────────────

ANALYSIS_QUESTION = ("Do I send the item back so the next run retries the login "
                     "against the staging realm, now that the support ticket about "
                     "the refused token was answered by the identity team?")
STALE = "The queue file `.claude/programs/fila/plan.yaml` is uncommitted: commit it."
REVIEW = ("# review\n\n**For you:** 1 decision and 0 tasks.\n\n" + STALE + "\n\n"
          "Register a defect: the digest counts the same round twice.\n\n"
          "```json cepa-decisoes\n"
          + __import__("json").dumps({"itens": [{
              "id": "a1", "contexto": "The login was refused.",
              "pergunta": ANALYSIS_QUESTION,
              "se_sim": "the login is tried again on staging",
              "se_nao": "the item stays stuck", "item_se_nao": "nenhum",
              "recomendo": "sim", "porque": "the ticket was answered"}]})
          + "\n```\n")
WITH_ANALYSIS = (
    "if ARGS and ARGS[1].startswith('/common:run-review'):\n"
    f"    sys.stdout.write({REVIEW!r})\n"
    "    sys.exit(0)\n"
    "marca(primeiro_pendente(), status='blocked', evidence='the realm refused')\n")


def test_run_with_analysis_shows_its_question_whole_and_corrects_the_stale_claim():
    import subprocess
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        binv = fake_claude(tmp, WITH_ANALYSIS)
        p, _ = run_until(root, binv, plan_of(root), ["--for", "2h", "--com-analise"],
                         extra_env={"COLUMNS": "80"})
        out = ANSI.sub("", p.stdout + p.stderr)
        nxt = out[out.rfind("── Next"):].split("\nWhat happened:")[0]
        check("a run com análise termina", p.returncode == 0, out[-1500:])
        check("a pergunta da análise é mais larga que o terminal",
              len(ANALYSIS_QUESTION) > 80)
        check("o Next traz a pergunta da análise inteira",
              squash(ANALYSIS_QUESTION) in squash(nxt), nxt)
        check("e o comando do item", pasteable(
            nxt, 'cepa queue answer fila a1 --answer "sim"'), nxt)
        revs = list((root / ".claude" / "programs" / "fila" / "until")
                    .glob("*.review.md"))
        text = revs[0].read_text(encoding="utf-8") if revs else ""
        flat = " ".join(text.split())
        check("o .review.md existe e traz a afirmação vencida da análise",
              len(revs) == 1 and STALE in text, str(revs))
        check("depois dela, a run anota que ela mesma commita a fila, o registro "
              "e o arquivo, e que não há nada para o dono commitar",
              "## After this analysis" in text
              and text.index("## After this analysis") > text.index(STALE)
              and "nothing for you to commit" in flat, text)
        check("e como conferir um defeito que a análise pede para registrar",
              "cepa feedback list" in text
              and text.index("cepa feedback list") > text.index("## After this analysis"),
              text)
        check("a nota aparece uma vez só", text.count("## After this analysis") == 1, text)
        committed = subprocess.run(
            ["git", "-C", str(root), "show", f"HEAD:{revs[0].relative_to(root)}"],
            capture_output=True, text=True) if revs else None
        check("e a nota está no commit da run, junto com a fila",
              committed is not None and committed.returncode == 0
              and "## After this analysis" in committed.stdout,
              (committed.stderr if committed else "sem review"))
        dirty = subprocess.run(["git", "-C", str(root), "status", "--porcelain"],
                               capture_output=True, text=True).stdout
        loose = [l for l in dirty.splitlines()
                 if l.endswith(("plan.yaml", ".jsonl", ".review.md"))]
        check("a afirmação da nota é verdadeira: a fila, o registro e o arquivo "
              "não ficaram sem commit no clone", not loose, dirty)
        check("o bloco de decisões continua legível depois da nota",
              load_module().analysis_decisions(text).get("itens"), text[-600:])


def test_a_label_wider_than_half_the_line_wraps_with_the_rest():
    """Found by tests/test_cepa_until_final_report.py at COLUMNS=60: the label
    before a command was kept whole on the first line and passed the width."""
    m = load_module()
    row = [(None, "       "),
           ("cinza", "the agent recorded no question; the item as the queue keeps it: "),
           ("ciano", "cepa queue show fila a3", m.COMMAND)]
    for room in (57, 37, 24):
        lines = ["".join(t for _c, t in ln) for ln in m.wrap_row(row, room)]
        text = "\n".join(lines)
        check(f"{room} colunas: nenhuma linha passa da largura",
              all(len(l) <= room for l in lines), text)
        check(f"{room} colunas: o rótulo sai inteiro e o comando também",
              "recorded no question; the item as the queue keeps it:" in squash(text)
              and pasteable(text, "cepa queue show fila a3"), text)


def test_the_note_about_the_runs_own_commit_is_written_once():
    """`commit_run_end` runs twice when a signal lands right after the normal end."""
    m = load_module()
    with tempfile.TemporaryDirectory() as tmp:
        review = Path(tmp) / "r.review.md"
        review.write_text("# review\n\nThe queue file is uncommitted.\n")
        m.note_records_commit(review)
        m.note_records_commit(review)
        text = review.read_text(encoding="utf-8")
        check("chamada duas vezes, a nota fica uma vez só",
              text.count("## After this analysis") == 1, text)
        check("a nota diz ao dono como conferir se um defeito já está registrado "
              "antes de registrá-lo de novo",
              "already registered" in " ".join(text.split())
              and "cepa feedback list" in text, text)
        missing = Path(tmp) / "nao-existe.review.md"
        m.note_records_commit(missing)
        check("sem análise não nasce um .review.md só com a nota", not missing.exists())


# ── the review.md cites installed commands ──────────────────────────────────

def test_installed_form_replaces_the_script_path_and_touches_nothing_else():
    m = load_module()
    f = m.installed_commands
    abs_plan = ("python3 /Users/x/.claude/plugins/cache/cepa/common/0.1.2/common/bin/"
                'cepa-plan answer q id --answer "sim" --repo /r')
    check("caminho absoluto de cepa-plan vira cepa queue",
          f(abs_plan) == 'cepa queue answer q id --answer "sim" --repo /r', f(abs_plan))
    check("caminho relativo de cepa-queue também",
          f("run `python3 common/bin/cepa-queue batch fila --max 1` now")
          == "run `cepa queue batch fila --max 1` now")
    check("cepa-until e cepa-run viram cepa run",
          f("python3 /a/common/bin/cepa-until pending --json") == "cepa run pending --json"
          and f("python3 common/bin/cepa-run land q/r --yes") == "cepa run land q/r --yes")
    check("cepa-until-digest vira cepa run digest",
          f("python3 common/bin/cepa-until-digest x.jsonl") == "cepa run digest x.jsonl")
    check("outro cepa-x vira cepa x",
          f("python3 /p/common/bin/cepa-feedback list") == "cepa feedback list")
    check("sem o caminho (python3 cepa-queue)",
          f("python3 cepa-queue status fila") == "cepa queue status fila")
    check("com ... no lugar do caminho",
          f("python3 .../common/bin/cepa-plan status") == "cepa queue status")
    for other in (
            "python3 /home/x/cepa-worktrees/cepa-until-2026-12-01-1625/tests/test_cepa_until.py",
            "python3 /a/cepa-worktrees/x.py", "python3 /p/cepa-run-state.json",
            "python3 /home/x/cepa-run/foo.py", "python3 common/bin/cepa-run.log",
            "python3 tests/test_cepa_until.py", "python3 common/bin/_run_digest.py"):
        check(f"um caminho que só contém cepa-<nome> fica como está: {other}",
              f(other) == other, f(other))
    check("o script no fim da frase, antes do ponto, também vira comando",
          f("I ran python3 common/bin/cepa-queue. Then") == "I ran cepa queue. Then")
    plain = ("The python3 script tests/x.py ran; cepa-queue is mentioned bare, and "
             "python3 -m pytest is not ours.\n```\nls common/bin\n```\n")
    check("o resto do texto fica como está", f(plain) == plain, f(plain))
    twice = f(abs_plan)
    check("aplicar duas vezes dá o mesmo", f(twice) == twice)


def test_analyze_run_writes_the_review_with_installed_commands():
    m = load_module()
    from test_cepa_until import CEPA_UNTIL  # noqa: F401
    raw = ("# review\n\nAnswer with `python3 /Users/x/.claude/plugins/cache/cepa/common/"
           '0.1.2/common/bin/cepa-plan answer q id --answer "sim" --repo /r`.\n')
    with tempfile.TemporaryDirectory() as tmp:
        binv = Path(tmp) / "bin"
        binv.mkdir()
        fake = binv / "claude"
        fake.write_text(f"#!{sys.executable}\nimport sys\nsys.stdout.write({raw!r})\n")
        fake.chmod(0o755)
        import os
        before = os.environ["PATH"]
        os.environ["PATH"] = f"{binv}:{before}"
        try:
            ledger = Path(tmp) / "r.jsonl"
            ledger.write_text("")
            path, error = m.analyze_run(Path(tmp), Path(tmp), ledger, True)
        finally:
            os.environ["PATH"] = before
        text = path.read_text(encoding="utf-8") if path else ""
        check("a análise roda", error is None and path is not None, str(error))
        check("o .review.md traz o comando instalado",
              'cepa queue answer q id --answer "sim" --repo /r' in text, text)
        check("...e nenhum python3 com caminho de script",
              "python3" not in text and "common/bin" not in text, text)


# ── the prompt of the analysis ──────────────────────────────────────────────

def test_run_review_prompt_states_the_four_rules():
    text = RUN_REVIEW.read_text(encoding="utf-8")
    flat = " ".join(text.replace("`", "").lower().split())
    check("comando para o dono na forma instalada",
          'cepa queue answer <fila> <id> --answer "' in text
          and "python3 common/bin/cepa-queue answer" not in text, "")
    check("manda escrever o comando do dono sem python3 nem caminho",
          "for the owner" in flat and "installed form" in flat, "")
    check("pergunta e tarefa inteiras, sem reticências",
          "never cut" in flat and "ellipsis" in flat, "")
    check("a run commita as marcas, o .jsonl e o .review.md logo depois",
          "commits the queue marks" in flat and ".review.md itself" in flat
          and "never report them as uncommitted" in flat, "")
    check("não pedir ao dono para commitar isso", "nor ask the owner to commit" in flat, "")
    check("antes de pedir registro de defeito, conferir se já está registrado",
          "already registered" in flat and "feedback" in flat
          and "backlog.md" in flat, "")


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"\n{name}")
            fn()
    sys.exit(1 if FAILURES else 0)
