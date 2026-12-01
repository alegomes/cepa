#!/usr/bin/env python3
"""Prose contract of /common:next for the `closed:` lines of `cepa-until pending`
(spec docs/spec/pouso-ja-feito-sai-da-lista.md, CS-9).

Run with `python3 tests/test_common_next_closed_lines.py` (needs nothing installed).

Why it exists: since CS-5, `cepa-until pending` closes the runs that already
landed and prints one `closed: queue <q> · run <r>: <landed|discarded>` line for
each, once. `/common:next` told the agent to list EVERY line of that output
under "Pendente com você", so a night that was just closed showed up as
something waiting for the owner — the opposite of what the line says.

Owner's answer at the launch of the run (2026-12-01): the `closed:` lines go in
a short block of their own, called "Fechado agora", right before "Pendente com
você", each line repeated verbatim.

What this does NOT prove: that the agent obeys the prose. Only that the prose
says it.
"""

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CMD = REPO / "common" / "commands" / "next.md"

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def _pending_bullet(text):
    """The bullet of step 2 about `cepa-until pending`, up to the next bullet."""
    m = re.search(r"^- \*\*`cepa-until` runs waiting to land\*\*.*?(?=^- \*\*)",
                  text, re.S | re.M)
    return m.group(0) if m else ""


def test_closed_lines_are_reported_as_closing_outside_pending():
    text = CMD.read_text(encoding="utf-8")
    bullet = _pending_bullet(text)
    check("o passo que lê `cepa-until pending` existe", bool(bullet),
          "não achei o item '`cepa-until` runs waiting to land' no passo 2")
    flat = " ".join(bullet.split())
    check("ele nomeia as linhas que começam com `closed:`",
          "`closed:`" in flat,
          "sem isso o agente lista o fechamento como espera")
    check("e manda relatá-las no bloco \"Fechado agora\"",
          "\"Fechado agora\"" in flat)
    check("fora de \"Pendente com você\"",
          re.search(r"never under \"Pendente com você\"|not under \"Pendente com você\"",
                    flat) is not None,
          "a instrução tem de excluir as linhas `closed:` da seção de espera")
    check("repetindo cada linha como veio",
          re.search(r"`closed:`[^.]*verbatim|verbatim[^.]*`closed:`", flat) is not None)
    check("e só as outras linhas continuam sob \"Pendente com você\"",
          re.search(r"(every other line|each other line|the other lines)[^.]*"
                    r"\"Pendente com você\"", flat) is not None,
          "hoje o texto manda listar CADA linha sob \"Pendente com você\"")
    check("a antiga ordem de listar cada linha sob \"Pendente com você\" sumiu",
          "List each line verbatim under \"Pendente com você\", with the "
          "`cepa-until land" not in flat)


def test_report_places_the_block_before_pending():
    text = CMD.read_text(encoding="utf-8")
    report = text.split("## Report", 1)[1] if "## Report" in text else ""
    check("o relatório lista \"Fechado agora\" entre os rótulos pt-BR",
          "\"Fechado agora\"" in report)
    m_label = re.search(r"\"Fechado agora\",\s*\"Pendente com você\"",
                        " ".join(report.split()))
    check("e o rótulo vem logo antes de \"Pendente com você\"", m_label is not None)
    i_closed = report.find("Closed just now")
    i_pending = report.find("Pending with you")
    check("o modelo do relatório mostra o bloco antes de \"Pending with you\"",
          0 <= i_closed < i_pending,
          f"Closed just now em {i_closed}, Pending with you em {i_pending}")
    check("e o bloco do modelo repete uma linha `closed:` como veio",
          re.search(r"Closed just now[^\n]*\n\s+closed: queue \S+ · run \S+: "
                    r"(landed|discarded)", report) is not None)


def main():
    for t in (test_closed_lines_are_reported_as_closing_outside_pending,
              test_report_places_the_block_before_pending):
        print(t.__name__)
        t()
    if FAILURES:
        print(f"\n✗ {len(FAILURES)} falha(s)")
        sys.exit(1)
    print("\n✓ tudo passou")


if __name__ == "__main__":
    main()
