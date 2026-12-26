#!/usr/bin/env python3
"""The builders break each changed behavior before handing off (queue
unproven-reasons-reach-the-builder, item CS-1).

Why it exists: from 2026-11-23 to 2026-12-23, repo cepa, 118 of 174 items
(68%) were bounced by `proof-reviewer` at least once, and the sampled reasons
were all the same: a changed line could be broken with no test going red. The
builder now does that break itself, following the skill
`break-before-handoff`.

Checked here:
  1. the skill exists with a closed `---` header, its name and a description;
  2. the `Skills` table row of each of the six builders cites it (the row, not
     any mention in the file);
  3. the skill forbids the builder the four paths (worktree, copy of the repo,
     `git stash`, file `git checkout`), each in its own `Never` bullet of the
     `Forbidden` section, so deleting the prohibition turns the check red;
  4. it names the `Breaks` report section and its two line formats;
  5. it states the waiver for tests marked `# real-claude check`;
  6. the step itself (four numbered items, in order: break, red, undo, green),
     and the rules around it, each in its own section, with the wording that
     carries the polarity pinned, so an inverted sentence goes red too;
  7. every normative sentence of the skill, whole, in the paragraph, item or
     bullet of its own section, and the agent lines the item changed, whole.
     Unpinned on purpose: explanation, provenance and the example block;
  8. (item CS-3) a diff with no changed behavior (only documentation, or only
     tests) still gets the section, as `Breaks: none (<reason>)` on its own
     line in a code block: reason mandatory, section never omitted, `none` only
     when no behavior changed; `When to apply` and the description say so too;
  9. (item CS-4) `pair-reviewer` cites the skill in its `Skills` row and its
     `Rules` answer `NEEDS-FIX` to a report without `Breaks`, each sentence
     pinned whole;
  10. (item CS-5) `code-reviewer` (build-hex) answers `REJECT`, and
     `engineering-lead` (build-team) sends the work back to the builder, on a
     report without `Breaks`: each cites the skill in its `Skills` row and its
     `Rules` bullet is pinned sentence by sentence and as a whole, so a
     sentence added to the bullet goes red too;
  11. (item break-skill-reaches-all-builders) the frontmatter of each of the six
     builders, not the body, preloads `common:break-before-handoff` under
     `skills:`; the `Output` row of the five builders of build-hex and
     build-team ends asking for the `Breaks` section; and in the three of
     build-hex the `**Breaks**` bullet sits inside `Output shape`, whole.

No dependencies — run with `tests/run-all.sh --quick test_break_before_handoff`.
"""

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
NAME = "break-before-handoff"
SKILL = REPO / "common/skills" / NAME / "SKILL.md"
BUILDERS = (
    "build-solo/agents/pair-dev.md",
    "build-hex/agents/domain-dev.md",
    "build-hex/agents/api-dev.md",
    "build-hex/agents/adapter-dev.md",
    "build-team/agents/backend-dev.md",
    "build-team/agents/frontend-dev.md",
)

# (section, label, sentence). "" is the text above the first `##`. Each sentence
# is pinned whole: deleting, inverting or qualifying it turns its check red.
SENTENCES = (
    ("", "achar a quebra antes do handoff",
     "Find that yourself, before the handoff."),
    ("When to apply", "a lista do que é mudança de comportamento",
     "Before handing off a change that alters behavior: a branch, a refusal, "
     "a message, an exit code, a value someone reads."),
    ("The step", "testes verdes primeiro",
     "First get the covering tests green."),
    ("The step", "listar os comportamentos mudados",
     "Then list the behaviors you changed."),
    ("The step", "uma quebra por comportamento",
     "One break per behavior (a branch, a refusal, a message), not one per "
     "line, and no cap on the count."),
    ("The step", "os quatro passos valem para cada comportamento",
     "For each behavior:"),
    ("The step", "quebrar no arquivo",
     "**Break it in the file itself.**"),
    ("The step", "como quebrar",
     "Edit the line: invert the condition, drop the refusal, change the "
     "message."),
    ("The step", "rodar e ver red",
     "**Run the test that covers it** and see it go red."),
    ("The step", "red de erro de sintaxe ou import não prova nada",
     "Read the failure: red from a syntax error or an import error proves "
     "nothing about the behavior."),
    ("The step", "desfazer restaurando o texto exato",
     "**Undo the break** with another edit, restoring the exact text you had."),
    ("The step", "rodar de novo e ver green",
     "**Run the test again** and see it green."),
    ("The step", "sem red, falta o caso",
     "If no test goes red, the case is missing (or the test passes through "
     "another branch)."),
    ("The step", "escrever o caso e repetir",
     "Write the missing test case and repeat the break."),
    ("The step", "teste fora do write lock",
     "If the test file is outside what you may write (a path-lock denies it), "
     "do not try to get around the lock and do not stop to ask: undo the "
     "break and list the behavior as `not broken: <what> (missing test case: "
     "<the case>; test path outside my write lock)`, so the lead "
     "(`engineering-lead`) routes the case to `qa-engineer`."),
    ("The step", "código de processos sob `cepa-isolate`",
     "If the broken line belongs to code that starts, stops or signals "
     "processes (shell scripts above all), run the broken version as "
     "`cepa-isolate -- <test command>`."),
    ("The step", "`cepa-isolate` recusou",
     "If `cepa-isolate` refuses to run, do not run the broken version without "
     "it: undo the break and list the behavior as `not broken`."),
    ("The step", "hook negou o `cepa-isolate`",
     "A hook that denies `cepa-isolate` counts the same as `cepa-isolate` "
     "refusing: do not run the broken version without it and do not stop to "
     "ask; undo the break and list the behavior as `not broken: <what> "
     "(cepa-isolate unavailable)`."),
    ("Forbidden", "a quebra é uma edição na própria árvore",
     "The break is an edit, undone by an edit, in the tree you are working in."),
    ("Forbidden", "nenhum dos caminhos abaixo é do builder",
     'None of the paths below is yours, not even to "be safe":'),
    ("Forbidden", "worktree, com qualquer flag",
     "Never run `git worktree add`, with any flag."),
    ("Forbidden", "cópia do repo",
     "Never copy the repo to `/tmp` or anywhere else."),
    ("Forbidden", "git stash", "Never run `git stash`."),
    ("Forbidden", "restaurar arquivo pelo git",
     "Never run `git checkout <ref> -- <file>`, or revert or restore a file "
     "through git in any other way."),
    ("Forbidden", "worktree descartável só do `proof-reviewer`",
     "Only `proof-reviewer` has a throwaway worktree."),
    ("The report", "uma linha por comportamento mudado",
     "Your report gets a `Breaks` section, one line per changed behavior, in "
     "one of these two formats:"),
    ("The report", "`broken` só para red visto",
     "`broken` is only for a red you saw in this session."),
    ("The report", "quebra só raciocinada é `not broken`",
     "A break you reasoned about but did not run is `not broken`, with the "
     "reason."),
    ("When to apply", "sem mudança de comportamento: pula o passo mas declara",
     "A change that alters no behavior skips the step but still declares "
     "`Breaks: none (<reason>)` in the report."),
    ("The report", "diff só de documentação ou só de teste também tem a seção",
     "A change that alters no behavior (a diff that touches only "
     "documentation, or only tests) still gets the `Breaks` section, with this "
     "single line:"),
    ("The report", "o motivo do `none` é obrigatório",
     "The reason is mandatory: it says why there is nothing to break, e.g. "
     "`Breaks: none (documentation only)`."),
    ("The report", "a seção nunca é omitida",
     "Never omit the section: a report without `Breaks` is read as a step that "
     "was skipped, not as \"nothing to break\"."),
    ("The report", "`none` só sem comportamento mudado",
     "`none` is only for a diff with no changed behavior: if any behavior "
     "changed, every changed behavior gets its `broken` or `not broken` line, "
     "and `none` is not allowed alongside them."),
    ("Waiver", "a dispensa vale só quando o único teste é real-claude",
     "A behavior whose only covering test is marked `# real-claude check` "
     "runs only with the real Claude."),
    ("Waiver", "não quebrar, não rodar, listar",
     "Do not break it and do not run it: list it as `not broken: <what> "
     "(real-claude check)`."),
    ("Before you hand off", "nenhuma quebra fica",
     "No break stays in the tree."),
    ("Before you hand off", "última rodada e `git diff`",
     "Run the covering tests one last time, after the last undo, and read "
     "`git diff`: every changed line must be one you mean to deliver."),
)

REVIEWER = "build-solo/agents/pair-reviewer.md"
# (label, sentence), all in the `## Rules` section of the reviewer.
REVIEWER_SENTENCES = (
    ("o relatório precisa da seção, pela skill",
     "**The builder's report needs a `Breaks` section** (skill "
     "`break-before-handoff`)."),
    ("comportamento mudado sem a seção é NEEDS-FIX e as notas citam `Breaks`",
     "When the diff changes behavior and the builder's report has no `Breaks` "
     "section, the verdict is `NEEDS-FIX` and the notes name `Breaks`."),
    ("sem mudança de comportamento, a seção ausente também é NEEDS-FIX",
     "A diff with no behavior change needs `Breaks: none (<reason>)` in the "
     "report, and a report without the section is `NEEDS-FIX` there too."),
    ("o reviewer não refaz as quebras",
     "Do not redo the breaks yourself."),
)

CODE_REVIEWER = "build-hex/agents/code-reviewer.md"
TEAM_LEAD = "build-team/agents/engineering-lead.md"
# file -> (label, sentence); in order, they are the whole `## Rules` bullet.
DEMAND_BULLETS = {
    CODE_REVIEWER: (
        ("o relatório precisa da seção, pela skill",
         "**The builder's report needs a `Breaks` section** (skill "
         "`break-before-handoff`)."),
        ("o relatório é o `RESULT.md` ou a resposta do builder",
         "The builder's report is its `RESULT.md` or its reply, and the section "
         "counts in either one."),
        ("comportamento mudado sem a seção é REJECT e o feedback cita `Breaks`",
         "When the diff changes behavior and the builder's report has no "
         "`Breaks` section, the verdict is `REJECT` and the feedback names "
         "`Breaks`."),
        ("sem mudança de comportamento, a seção ausente também é REJECT",
         "A diff with no behavior change needs `Breaks: none (<reason>)` in "
         "the report, and a report without the section is `REJECT` there too."),
        ("o reviewer não refaz as quebras",
         "Do not redo the breaks yourself."),
    ),
    TEAM_LEAD: (
        ("o relatório precisa da seção, pela skill",
         "**The builder's report needs a `Breaks` section** (skill "
         "`break-before-handoff`)."),
        ("comportamento mudado sem a seção volta ao builder, citando `Breaks`",
         "When the diff changes behavior and the builder's report has no "
         "`Breaks` section, send the work back to that builder, naming "
         "`Breaks`, before you reply to the orchestrator."),
        ("sem mudança de comportamento, a seção ausente também volta",
         "A diff with no behavior change needs `Breaks: none (<reason>)` in "
         "the report, and a report without the section goes back to the "
         "builder there too."),
        ("o lead não refaz as quebras",
         "Do not redo the breaks yourself."),
    ),
}

OTHER_BUILDERS = tuple(b for b in BUILDERS if not b.startswith("build-solo/"))
HEX_BUILDERS = tuple(b for b in BUILDERS if b.startswith("build-hex/"))
# The last `·` item of the `Output` row.
OUTPUT_ASK = (
    "`Breaks` section, never omitted: one `broken:` or `not broken:` line per "
    "changed behavior, or `Breaks: none (<reason>)` (skill "
    "`break-before-handoff`)")
# The bullet of `## Output shape (RESULT.md)` in build-hex.
BREAKS_BULLET = (
    "- **Breaks**: never omitted. One `broken: <what> -> red: <test>` or `not "
    "broken: <what> (<reason>)` line per changed behavior, or `Breaks: none "
    "(<reason>)` when no behavior changed (skill `break-before-handoff`).")

NO_TEST_EXCEPTION = (
    "Exception: the runs `break-before-handoff` asks for — the covering test "
    "of each behavior you broke, before and after the undo.")
NO_TEST_BULLETS = {
    "build-team/agents/backend-dev.md":
        "- **Don't run tests** — that's `qa-engineer`'s job. A one-off "
        "invocation of your code is fine. " + NO_TEST_EXCEPTION,
    "build-team/agents/frontend-dev.md":
        "- **Don't run tests** — that's `qa-engineer`'s job. A build is fine "
        "to confirm it compiles. " + NO_TEST_EXCEPTION,
}
FRONTEND_PURPOSE = (
    "You read 2-3 sibling files first to match conventions, write real "
    "runnable code, and use Bash only for build/typecheck and the test runs "
    "`break-before-handoff` asks for — never for env mutation.")

FAILS = []


def check(label, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + label)
    if not ok:
        FAILS.append(label)
        if detail:
            print("     " + detail.replace("\n", "\n     "))


def read(path):
    """'' for a missing file, so every check on it fails instead of skipping."""
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def flat(text):
    return " ".join(text.split())  # the markdown wraps lines


def header(text):
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    return m.group(1) if m else ""


def section(text, title):
    """Body of the `## <title...>` section, or ''."""
    m = re.search(r"^## " + title + r"[^\n]*\n(.*?)(?=^## |\Z)", text,
                  re.S | re.M)
    return m.group(1) if m else ""


def skills_row(text):
    """Names listed in the agent's `| Skills | a, b |` table row."""
    m = re.search(r"^\|\s*Skills\s*\|([^|\n]*)\|\s*$", text, re.M)
    return [s.strip(" `") for s in m.group(1).split(",")] if m else []


def test_skill_header():
    head = header(read(SKILL))
    check("a skill existe com cabeçalho `---` fechado", bool(head),
          str(SKILL))
    check(f"o cabeçalho traz name: {NAME}",
          re.search(rf"^name:\s*{NAME}\s*$", head, re.M) is not None)
    check("o cabeçalho traz uma description não vazia",
          re.search(r"^description:[ \t]*\S", head, re.M) is not None)


def test_builders_cite_the_skill():
    for rel in BUILDERS:
        row = skills_row(read(REPO / rel))
        check(f"{rel}: a linha Skills cita {NAME}", NAME in row,
              f"linha: {row}")


def preloaded_skills(text):
    """Entries of the `skills:` list of the frontmatter."""
    m = re.search(r"^skills:[ \t]*\n((?:[ \t]+-[^\n]*(?:\n|$))+)",
                  header(text), re.M)
    return re.findall(r"-[ \t]*(\S+)", m.group(1)) if m else []


def test_builders_preload_the_skill():
    for rel in BUILDERS:
        got = preloaded_skills(read(REPO / rel))
        check(f"{rel}: the frontmatter preloads common:{NAME}",
              f"common:{NAME}" in got, f"skills: {got}")


def test_output_row_asks_for_breaks():
    for rel in OTHER_BUILDERS:
        m = re.search(r"^\|\s*Output\s*\|([^|\n]*)\|\s*$", read(REPO / rel),
                      re.M)
        last = m.group(1).split("\u00b7")[-1].strip() if m else ""
        check(f"{rel}: the Output row asks for `Breaks`", last == OUTPUT_ASK,
              f"last item: {last!r}")


def test_output_shape_has_the_breaks_bullet():
    for rel in HEX_BUILDERS:
        bullets = units(read(REPO / rel), "Output shape")
        check(f"{rel}: `Output shape` has the whole `Breaks` bullet",
              BREAKS_BULLET in bullets, f"section: {bullets}")


def test_no_test_rule_names_the_exception():
    for rel in ("build-team/agents/backend-dev.md",
                "build-team/agents/frontend-dev.md"):
        bullet = next((ln for ln in read(REPO / rel).splitlines()
                       if ln.startswith("- **Don't run tests**")), "")
        check(f"{rel}: o bullet `Don't run tests` excetua {NAME}",
              f"Exception: the runs `{NAME}` asks for" in bullet,
              f"bullet: {bullet!r}")


def test_forbidden_paths():
    body = section(read(SKILL), "Forbidden")
    bullets = [flat(b) for b in re.split(r"\n(?=- )", body)
               if b.lstrip().startswith("- Never ")]
    paths = (
        ("worktree", ("git worktree",)),
        ("cópia do repo", ("copy the repo",)),
        ("git stash", ("git stash",)),
        ("git checkout de arquivo", ("git checkout", "file")),
    )
    for label, terms in paths:
        check(f"a seção Forbidden proíbe: {label}",
              any(all(t in b for t in terms) for b in bullets),
              f"bullets `- Never`: {bullets}")


def test_breaks_section():
    body = section(read(SKILL), "The report")
    check("o relatório ganha a seção `Breaks`", "`Breaks` section" in flat(body))
    lines = [ln.strip() for ln in body.splitlines()]
    check("formato `broken: <what> -> red: <test>`",
          "broken: <what> -> red: <test>" in lines)
    check("formato `not broken: <what> (<reason>)`",
          "not broken: <what> (<reason>)" in lines)


def test_breaks_none_line():
    body = section(read(SKILL), "The report")
    blocks = [[ln.strip() for ln in b.splitlines()]
              for b in re.findall(r"^```[^\n]*\n(.*?)^```", body, re.S | re.M)]
    check("formato `Breaks: none (<reason>)` sozinho num bloco de código",
          ["Breaks: none (<reason>)"] in blocks, f"blocos: {blocks}")


def test_description_covers_no_behavior_change():
    m = re.search(r"^description:[ \t]*(.*)$", header(read(SKILL)), re.M)
    description = m.group(1) if m else ""
    check("a description diz que sem mudança de comportamento se declara "
          "`none` em `Breaks`, com o motivo",
          has_sentence(description,
                       "A change that alters no behavior still declares "
                       "`none` under `Breaks`, with the reason."),
          f"description: {description!r}")


def test_real_claude_waiver():
    paragraphs = [flat(p) for p in re.split(r"\n\s*\n", read(SKILL))]
    check("dispensa do `# real-claude check`: não rodar e listar como not broken",
          any("`# real-claude check`" in p
              and "not broken: <what> (real-claude check)" in p
              and "do not break it" in p.lower()
              and "do not run it" in p.lower() for p in paragraphs))


def test_test_path_outside_write_lock():
    paragraphs = [flat(p) for p in re.split(r"\n\s*\n", read(SKILL))]
    terms = (
        "outside what you may write",
        "do not try to get around the lock",
        "do not stop to ask",
        "undo the break",
        "`not broken: <what> (missing test case: <the case>; "
        "test path outside my write lock)`, "
        "so the lead (`engineering-lead`) routes the case to `qa-engineer`",
    )
    check("teste fora do write lock: não contornar, não parar, listar como "
          "not broken",
          any("Write the missing test case" in p
              and all(t in p.lower() for t in terms) for p in paragraphs))


def test_isolate_denial_is_a_refusal():
    paragraphs = [flat(p) for p in re.split(r"\n\s*\n", read(SKILL))]
    terms = (
        "a hook that denies `cepa-isolate` counts the same as "
        "`cepa-isolate` refusing",
        "do not stop to ask",
        "`not broken: <what> (cepa-isolate unavailable)`",
    )
    check("hook que nega o `cepa-isolate` vale como recusa: not broken, "
          "sem parar",
          any("`cepa-isolate -- <test command>`" in p
              and all(t in p.lower() for t in terms) for p in paragraphs))


def test_frontend_purpose_names_the_exception():
    body = section(read(REPO / "build-team/agents/frontend-dev.md"), "Purpose")
    clause = re.search(r"use Bash only for [^—.]*", flat(body))
    clause = clause.group(0) if clause else ""
    check(f"frontend-dev: o Purpose cita {NAME} junto de build/typecheck",
          "build/typecheck" in clause and f"`{NAME}`" in clause,
          f"oração: {clause!r}")


def skill_paragraphs(title):
    body = section(read(SKILL), title)
    return [flat(p) for p in re.split(r"\n\s*\n", body) if p.strip()]


def test_step_is_break_red_undo_green():
    body = section(read(SKILL), "The step")
    items = re.findall(r"^(\d+)\. (.*(?:\n[ \t]+\S.*)*)", body, re.M)
    numbers = [n for n, _ in items]
    check("The step traz quatro itens numerados, de 1 a 4",
          numbers == ["1", "2", "3", "4"], f"números: {numbers}")
    steps = (
        ("quebrar no próprio arquivo",
         "**Break it in the file itself.**"),
        ("rodar o teste que cobre e ver red",
         "**Run the test that covers it** and see it go red."),
        ("desfazer com outra edição",
         "**Undo the break** with another edit"),
        ("rodar de novo e ver green",
         "**Run the test again** and see it green."),
    )
    for i, (label, start) in enumerate(steps):
        item = flat(items[i][1]) if i < len(items) else ""
        check(f"passo {i + 1}: {label}", item.startswith(start),
              f"item: {item!r}")


def test_green_first_and_one_break_per_behavior():
    paragraphs = skill_paragraphs("The step")
    check("antes de quebrar: deixar os testes que cobrem verdes",
          any(p.startswith("First get the covering tests green. ")
              for p in paragraphs))
    check("uma quebra por comportamento, não por linha, sem teto",
          any("One break per behavior (a branch, a refusal, a message), "
              "not one per line, and no cap on the count." in p
              for p in paragraphs))


def test_missing_case_is_written():
    check("nenhum teste ficou red: escrever o caso que falta e repetir a quebra",
          any(p.startswith("If no test goes red, the case is missing")
              and ". Write the missing test case and repeat the break. " in p
              for p in skill_paragraphs("The step")))


def test_process_code_runs_under_isolate():
    paragraphs = [p for p in skill_paragraphs("The step")
                  if p.startswith("If the broken line belongs to code that "
                                  "starts, stops or signals processes")]
    check("código de processos: rodar a versão quebrada sob `cepa-isolate`",
          any("(shell scripts above all), run the broken version as "
              "`cepa-isolate -- <test command>`." in p for p in paragraphs),
          f"parágrafos: {paragraphs}")
    check("`cepa-isolate` recusou: não rodar a versão quebrada sem ele",
          any(". If `cepa-isolate` refuses to run, do not run the broken "
              "version without it: undo the break and list the behavior as "
              "`not broken`." in p for p in paragraphs),
          f"parágrafos: {paragraphs}")


def test_broken_means_a_red_seen():
    check("`broken` só para red visto na sessão; quebra só raciocinada é "
          "`not broken`",
          "`broken` is only for a red you saw in this session. A break you "
          "reasoned about but did not run is `not broken`, with the reason."
          in skill_paragraphs("The report"))


def test_no_break_stays_in_the_tree():
    paragraphs = skill_paragraphs("Before you hand off")
    check("antes do handoff: nenhuma quebra fica na árvore",
          any(p.startswith("No break stays in the tree. ")
              for p in paragraphs), f"parágrafos: {paragraphs}")
    check("antes do handoff: última rodada após o último undo e ler `git diff`",
          any(". Run the covering tests one last time, after the last undo, "
              "and read `git diff`: every changed line must be one you mean "
              "to deliver." in p for p in paragraphs),
          f"parágrafos: {paragraphs}")


def test_description_and_when_to_apply():
    m = re.search(r"^description:[ \t]*(.*)$", header(read(SKILL)), re.M)
    description = m.group(1) if m else ""
    check("a description diz quando: antes do handoff de mudança de "
          "comportamento",
          description.startswith(
              "Use before handing off any change that alters behavior."),
          f"description: {description!r}")
    check("a description diz o quê: quebrar, ver red, desfazer, `Breaks`",
          "Break each changed behavior in the file, see a test go red, undo "
          "the break, and list every break in the `Breaks` section" in
          description, f"description: {description!r}")
    check("When to apply: antes do handoff de mudança que altera comportamento",
          any(p.startswith("Before handing off a change that alters behavior:")
              for p in skill_paragraphs("When to apply")))


def test_no_revert_through_git():
    body = section(read(SKILL), "Forbidden")
    bullets = [flat(b) for b in re.split(r"\n(?=- )|\n\s*\n", body)
               if b.startswith("- Never ")]
    check("a seção Forbidden proíbe reverter arquivo pelo git de qualquer outro "
          "jeito",
          any(", or revert or restore a file through git in any other way." in b
              for b in bullets), f"bullets `- Never`: {bullets}")


def units(text, title):
    """Paragraphs, list items and bullets of one section, each on one line."""
    if title:
        body = section(text, title)
    else:
        body = text[len(header(text)):].split("\n## ")[0]
    return [flat(u) for u in re.split(r"\n\s*\n|\n(?=- |\d+\. )", body)
            if u.strip()]


def has_sentence(unit, sentence):
    """The sentence whole: starts the unit or follows a period, not a prefix
    such as "Optionally," glued to it."""
    return re.search(r"(?:^(?:- )?|\.\*{0,2} )" + re.escape(sentence) +
                     r"(?= |$)", unit) is not None


def test_normative_sentences():
    text = read(SKILL)
    for title, label, sentence in SENTENCES:
        check(f"[{title or 'abertura'}] {label}",
              any(has_sentence(u, sentence) for u in units(text, title)),
              f"frase: {sentence!r}")


def test_agent_lines_whole():
    for rel, bullet in NO_TEST_BULLETS.items():
        check(f"{rel}: o bullet `Don't run tests` inteiro, com o limite da "
              "exceção", bullet in read(REPO / rel).splitlines())
    body = flat(section(read(REPO / "build-team/agents/frontend-dev.md"),
                        "Purpose"))
    check("frontend-dev: a frase do Purpose sobre Bash, inteira",
          has_sentence(body, FRONTEND_PURPOSE), f"Purpose: {body!r}")


def test_pair_reviewer_demands_the_section():
    text = read(REPO / REVIEWER)
    row = skills_row(text)
    check(f"{REVIEWER}: a linha Skills cita {NAME}", NAME in row,
          f"linha: {row}")
    for label, sentence in REVIEWER_SENTENCES:
        check(f"pair-reviewer: {label}",
              any(has_sentence(u, sentence) for u in units(text, "Rules")),
              f"frase: {sentence!r}")


def test_code_reviewer_and_team_lead_demand_the_section():
    for rel, sentences in DEMAND_BULLETS.items():
        text = read(REPO / rel)
        row = skills_row(text)
        check(f"{rel}: a linha Skills cita {NAME}", NAME in row,
              f"linha: {row}")
        rules = units(text, "Rules")
        for label, sentence in sentences:
            check(f"{rel}: {label}",
                  any(has_sentence(u, sentence) for u in rules),
                  f"frase: {sentence!r}")
        bullet = "- " + " ".join(s for _, s in sentences)
        check(f"{rel}: o bullet de `Breaks` inteiro, sem ressalva a mais",
              bullet in rules, f"bullet: {bullet!r}")


def main():
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    if FAILS:
        print(f"\n{len(FAILS)} falha(s)")
        return 1
    print("\ntudo ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
