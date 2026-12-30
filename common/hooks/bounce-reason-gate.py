#!/usr/bin/env python3
"""PreToolUse hook: block bouncing a card back without a structured reason.

Sibling of summary-nulls-gate.py, one seam later in the card's life. A card
returned from Review with only "not proven" (or, worse, moved to some
attention-shaped status with no comment at all) forces the next session to
re-derive WHY from the diff. The reason is cheap to write once and expensive
to reconstruct — so the gate makes writing it the only way through.

Mechanism (deliberately the same string-match technique as the nulls gate —
a new mechanism would be a new failure mode):
  - Matches the Atlassian MCP comment tools (any server prefix):
    addCommentToJiraIssue (cloud connector) / jira_add_comment (mcp-atlassian).
  - Only gates comments that ARE a bounce-back: a heading line carrying a
    recognized return marker (UNPROVEN, "returning for rework", "devolvendo",
    "bounce"...). Every other comment passes untouched.
  - Requires a labeled `Reason:` / `Motivo:` field WITH text. Unlike the nulls
    gate, emptiness IS judged here: a bare label carries none of the
    information the field exists to carry.

Anexed discipline, enforced in prose (prove.md / prove-drain.md /
atlassian-expert.md), not here: "Attention" is not a state. Name the real
condition — Blocked / Deferred / Dropped — plus the reason.

Exit codes:
  0 — allowed
  2 — blocked (stderr reaches the agent so it can self-correct)
"""

import json
import re
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _jiramut as J  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _telemetry as T  # noqa: E402

# Same structural markers as summary-nulls-gate: Jira comments arrive in wiki
# markup (`h3. Label`) as often as in markdown, and a markdown-only gate is
# blind to the format its own callers naturally use.
MARKER = r"(?:\*\*|__|#{1,6}\s*|h[1-6]\.\s*|[-*+]\s+)"

# A bounce is any comment whose HEADING announces a return. Matching on the
# heading (not anywhere in the body) is what keeps a PROVEN summary that
# merely mentions the word from being gated.
#
# Both halves of that sentence were false until 2026-07-31, and each alone was
# enough to bar an APPROVAL comment whose body said "que devolveria 403":
#   1. `devolv\w*` matched `devolveria`/`devolver` — a method returning a
#      VALUE, not a card being returned. Only the forms that actually announce
#      a card coming back are listed now.
#   2. `{MARKER}?` was optional, so `^{MARKER}?[^\n]*?` matched ANY line, and
#      the "heading, not anywhere in the body" promise never held.
#
# The second fix was only half a fix, and the other half broke again on
# 2026-08-03: requiring a marker still let ANY marked line in the body count as
# a heading, so a bullet or a bold note saying *not* to fail the card —
# `* Não marcar como UNPROVEN: a cobertura externa existe.` — was read as the
# card being failed. Same family as (1): a MENTION taken for a DECLARATION.
# The heading is now one position and only one: the first non-empty line.
# A marker on it is optional — `## Proof gate — UNPROVEN` and a bare
# `UNPROVEN, returning for rework` are both headings; neither is body.
BOUNCE_MARKERS = (
    r"UNPROVEN",
    r"returning\s+for\s+rework",
    r"returning\s+to\b",
    r"sending\s+back",
    r"bounce(?:[-\s]?back)?",
    r"devolvend[oa]",          # devolvendo / devolvenda
    r"devolvid[oa]",           # devolvido / devolvida
    r"devolu[çc][ãa]o",        # devolução
    r"retornando\s+para",
)
_BOUNCE_ALT = "|".join(BOUNCE_MARKERS)

# The announcement itself, wherever it sits in the heading line. Whether the
# heading carries a `##` / `**` / bullet marker makes no difference — the
# position is what qualifies it as a heading, so the marker is not matched.
BOUNCE_PLAIN_RE = re.compile(rf"(?:{_BOUNCE_ALT})", re.IGNORECASE)


def is_bounce(body: str) -> bool:
    """True when the comment's HEADING announces a card coming back.

    The heading is the first non-empty line, and nothing else. A return
    announced further down is body text — a mention, not the verdict.
    """
    for line in body.splitlines():
        if line.strip():
            return bool(BOUNCE_PLAIN_RE.search(line))
    return False

REASON_LABELS = (r"Reason", r"Motivo", r"Raz[ãa]o")

# Labeled AND followed by text on the same line. The `[^\S\n]*` keeps the
# match on one line: a label whose value lives on the next line is handled
# separately, so we can tell "no value" from "value below the heading".
REASON_INLINE_RE = re.compile(
    rf"{MARKER}\s*(?:{'|'.join(REASON_LABELS)})\s*:?\s*\**[^\S\n]*(?P<value>\S[^\n]*)",
    re.IGNORECASE,
)
# Heading-style: `### Reason` / `h3. Motivo` with the text on following lines.
# The value line must NOT itself start a labeled field — otherwise an empty
# `**Reason:**` followed by `**Artifact:** ...` would read as answered, which
# is exactly the silent-omission shape this gate exists to catch.
REASON_BLOCK_RE = re.compile(
    rf"^{MARKER}\s*(?:{'|'.join(REASON_LABELS)})\s*:?\s*\**\s*$\n+"
    rf"(?!{MARKER})(?P<value>\S[^\n]*)",
    re.MULTILINE | re.IGNORECASE,
)
# No marker at all — used only to distinguish "never answered" from
# "answered in a shape I don't recognize", same as the nulls gate.
REASON_BARE_RE = re.compile(
    rf"(?:{'|'.join(REASON_LABELS)})\s*:\s*(?P<value>\S[^\n]*)", re.IGNORECASE
)

# A value has to carry information. Bold/emphasis leftovers and punctuation
# are stripped before measuring so `**Reason:** **` doesn't read as content.
MIN_REASON_CHARS = 3

BODY_FIELDS = ("commentBody", "comment", "body", "text", "commentText")


def extract_body(tool_input: dict) -> str | None:
    for f in BODY_FIELDS:
        v = tool_input.get(f)
        if isinstance(v, str) and v.strip():
            return v
    return None


def reason_value(body: str) -> str | None:
    """The labeled reason's text, or None when there is no labeled reason."""
    for rx in (REASON_INLINE_RE, REASON_BLOCK_RE):
        m = rx.search(body)
        if m:
            return m.group("value")
    return None


def is_substantive(value: str) -> bool:
    return len(re.sub(r"[\s*_`~.:\-–—]", "", value)) >= MIN_REASON_CHARS


def main():
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        print("[bounce-reason-gate] could not parse hook payload; allowing",
              file=sys.stderr)
        sys.exit(0)

    tool_name = payload.get("tool_name", "")
    # Reconhecimento por EFEITO, nao por nome de ferramenta (ver _jiramut).
    _mut = J.classify(payload)
    if _mut is None:
        sys.exit(0)
    # A opacidade se checa ANTES de filtrar por tipo: uma mutacao que nao da
    # para ler pode ser justamente a que este gate guarda. Filtrar primeiro
    # deixava `twg api ... -X POST` escapar por nao ser classificavel.
    if _mut["opaque"]:
        J.block(_mut, "bounce-reason-gate")
    if _mut["kind"] != "comment":
        sys.exit(0)

    body = extract_body(_mut["tool_input"])
    if body is None:
        # Can't see the comment body -> can't gate. Never spuriously block.
        sys.exit(0)

    if not is_bounce(body):
        sys.exit(0)

    value = reason_value(body)
    if value is not None and is_substantive(value):
        sys.exit(0)

    if value is None and REASON_BARE_RE.search(body):
        diagnosis = (
            "[bounce-reason-gate] BLOCKED: the reason is there but NOT in a "
            "recognized format.\n"
            "  Prefix the label with `**bold**`, a heading (`###` or `h3.`), or a\n"
            "  list bullet. Do NOT re-write the reason; only its markup is wrong.\n"
        )
    elif value is None:
        diagnosis = (
            "[bounce-reason-gate] BLOCKED: this comment sends a card back but "
            "carries no **Reason:** / **Motivo:** field.\n"
        )
    else:
        diagnosis = (
            "[bounce-reason-gate] BLOCKED: the **Reason:** label is present but "
            "empty.\n"
            "  A bare label carries none of the information the field exists for.\n"
        )

    print(
        f"{diagnosis}"
        f"  A bounce-back must say WHY, structurally, so the next session does not\n"
        f"  re-derive it from the diff:\n"
        f"    **Reason:** <what is wrong / missing, concretely — file:line or the\n"
        f"      external test that must exist to close it>\n"
        f"  And name the real condition instead of an attention-shaped status:\n"
        f"  Blocked (waiting on X) | Deferred (until Y) | Dropped (because Z).\n"
        f"  'Attention' is not a state. Add the reason and re-post — never delete\n"
        f"  the heading to dodge the gate.",
        file=sys.stderr,
    )
    T.emit("hook_refusal", hook="bounce-reason-gate")
    sys.exit(2)


if __name__ == "__main__":
    main()
