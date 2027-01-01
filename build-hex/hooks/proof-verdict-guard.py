#!/usr/bin/env python3
"""PreToolUse hook for the build-hex topology — proof-verdict integrity gate.

The proof-reviewer's own routing already forbids it (proof-reviewer.md,
"Verdict routing"): a proof artifact whose `verdict: proven` sits next to a
level with status `skipped` / `assumed` / `survived` / `gap`, or an
`l4_adversarial_input` with `findings`, is a protocol violation, never a
"waiver." Yet it has happened more than once (WEGO-1711, WEGO-1785): the agent
recorded the gap honestly in the levels but stamped `verdict: proven` anyway.

Prose rules that are already clear and still get violated need enforcement, not
more prose. This hook reads the `.claude/proof/<KEY>.yaml` the agent is about to
Write, recomputes the verdict mechanically from the level statuses, and BLOCKS
the write when the declared `verdict: proven` contradicts them — telling the
agent the verdict it must write instead.

The verdict is recomputed ONLY for an artifact that declares `verdict: proven`.
Level names, `l2_coverage`, L4 decisions and the `proof_level` value are checked
under ANY verdict. Outside `ui-*` artifacts (ui-proof-verdict-guard.py owns
them), three more things block:

- a `proven` with a top-level `unproven_reasons`, whatever its value (CS-8).
  `needs-human` is not asked for the field nor refused for it;

- a verdict that holds the word `unproven` (any case, also inside a list or a
  mapping) without `unproven_reasons`, a non-empty list of names. With PyYAML,
  each name must be exactly one of `UNPROVEN_REASONS`, and `other` also needs a
  non-blank top-level text in `unproven_reason_text` (CS-7);
- a file that cannot be read in the standard form. With PyYAML, a mapping with
  more than one `verdict` key, or with a column-0 `verdict:` line that is not
  that key, is refused. A file that is
  not one YAML mapping (empty included) passes only when its last `verdict:` line
  says `proven` or `needs-human` AND the word `unproven` appears nowhere in it.
  Without PyYAML, only a `proven` or `needs-human` file in the canonical shape
  that `shape_problem` accepts passes (a `proven` one without a column-0
  `unproven_reasons:`); an `unproven` is always refused.

With PyYAML, the reasons are also required when the text readers of the harness
would read `unproven` (an empty `verdict:` above an `unproven:` key). Otherwise
a missing verdict in a readable mapping is not judged.

Within a `proven`, though, it fails CLOSED: statuses are checked against a
closed enum PER LEVEL, so an unrecognized value blocks instead of passing. The
first version used a denylist of forbidden statuses, and WEGO-1779/1793 walked
straight through it with an `l4_adversarial_input.status: n/a` the schema never
offered — while WEGO-1962 encoded the same situation as `skipped` and was routed
to NEEDS-HUMAN. Honest encoding punished, invented value rewarded; `banana`
would have passed too.

This is NOT agent-scoped: verdict integrity must hold no matter who writes the
artifact, so there is no agent allowlist here.

The `proof_verdict` telemetry event of an accepted `unproven` carries the list
as `reasons` (CS-9); `unproven_reason_text` stays out of the ledger.

Every refused file is kept, byte for byte, in `refused-proofs/` under the
telemetry dir, and the event of the refusal names it in `refused_file` (null when
saving failed). A refused Write never reaches disk, so there is no other copy.

`proof_level` is `none` or `full`; a file without it is judged as before, any
other value blocks.

A `proven` with `proof_level: none` waives the proof, so it is also checked
against git: the hook recomputes the diff `base_commit..head_commit` recorded in
the file and blocks unless every changed file is plain markdown. A diff that
cannot be computed, or an empty one, blocks too.

An artifact that cites the mechanical mutation (`technique` with `mechanical`)
is checked against `docs/proof/<item>.mutants.yaml`. Under ANY verdict it blocks
when that file does not exist, when its last line is not
`digest: sha256:<hex>` of the text above it, or when its `head_commit` is not the
artifact's (at least 7 characters of it). A file that is not readable YAML and
cites the mutation blocks too. A `proven` must also cite every break that is not
`killed` and every `not_mutated` line in
`levels.l3_load_bearing.perturbation.results`.

Exit codes:
  0 — allowed (not a proof artifact, or verdict consistent)
  2 — blocked (stderr message reaches the agent so it can self-correct)
"""

import glob
import hashlib
import json
import os
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path
# The plugin's own PyYAML copy goes FIRST so it wins over any installed one
# (docs/spec/cepa-roda-sem-pyyaml-instalado.md).
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_vendor"))


def _telemetry_dir() -> Path:
    return Path(os.environ.get("CEPA_TELEMETRY_DIR") or (Path.home() / ".claude" / "cepa-telemetry"))


def keep_refused(card: str, content: str):
    """Copy of a refused proof under `refused-proofs/` in the telemetry dir.
    Returns the path relative to that dir, or None when saving failed: the
    refusal stands either way."""
    try:
        # cut by bytes: a file name holds 255 of them
        stem = card.encode("utf-8", "replace")[:150].decode("utf-8", "ignore")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        rel = f"refused-proofs/{stem}.{stamp}-{os.getpid()}.yaml"
        target = _telemetry_dir() / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "xb") as f:
            f.write(content.encode("utf-8", "surrogatepass"))
        return rel
    except Exception:
        return None


def _t_emit(event: str, cwd: str = None, **fields) -> None:
    """Minimal inline mirror of common/hooks/_telemetry.py (cross-plugin import
    is fragile across versioned cache dirs, so the ~20 lines are duplicated).
    Same ledger, same shape: ~/.claude/cepa-telemetry/events-YYYY-MM.jsonl.
    Strictly fail-silent."""
    try:
        import subprocess
        repo = ""
        try:
            out = subprocess.run(
                ["git", "-C", cwd or os.getcwd(), "rev-parse",
                 "--path-format=absolute", "--git-common-dir"],
                capture_output=True, text=True, timeout=5)
            if out.returncode == 0:
                common = out.stdout.strip()
                repo = Path(common).parent.name if common.endswith("/.git") else Path(common).name
        except Exception:
            pass
        entry = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "event": event, "repo": repo}
        entry.update(fields)
        tdir = _telemetry_dir()
        tdir.mkdir(parents=True, exist_ok=True)
        with open(tdir / f"events-{entry['ts'][:7]}.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
    except Exception:
        pass

# A level whose status is in UNPROVEN_STATUSES routes the card to UNPROVEN;
# anything else forbidding `proven` routes to NEEDS-HUMAN. Both forbid `proven`.
# Mirrors the "Verdict routing" section of build-hex/agents/proof-reviewer.md.
UNPROVEN_STATUSES = {"survived", "green-at-base", "green_at_base"}
NEEDS_HUMAN_STATUSES = {"skipped", "assumed", "gap", "findings"}
FORBIDDING_STATUSES = UNPROVEN_STATUSES | NEEDS_HUMAN_STATUSES

# The closed enum per level. A denylist let ANY unrecognized string through:
# WEGO-1779 and WEGO-1793 reached `proven` with `l4_adversarial_input.status:
# n/a` — a value the schema never offered — while WEGO-1962 encoded the same
# situation as `skipped` and was routed to NEEDS-HUMAN. Same scenario, opposite
# verdict, and a typo like `banana` would have passed just as easily. A gate
# must fail CLOSED: a status this table does not know is a block, not a pass.
ALLOWED_STATUSES = {
    "l3_load_bearing.pit.status": {"ran", "absent", "n/a"},
    "l3_load_bearing.perturbation.status": {"pass", "survived", "skipped"},
    "l2_coverage.status": {"pass", "gap", "assumed", "waived"},
    "l4_adversarial_input.status": {"clean", "findings", "skipped", "n/a",
                                    "waived"},
    "bugfix_regression_red_at_base.status": {"pass", "green-at-base",
                                             "green_at_base", "n/a"},
}
KNOWN_STATUSES = set().union(*ALLOWED_STATUSES.values())

# The level names are also a closed set. Artifacts written by earlier versions
# use another spelling for the SAME levels
# (`l2_external_coverage`, `l3_diff_mutation`, `bugfix_regression_red_on_base`),
# and the two coexist on disk today. Whoever reads those files needs to know
# both or reads half of the base: the `/board-flow:decide` classifier got
# 7 of 33 cards wrong because of this, including WEGO-1698, which the
# documentation itself uses as an example. The old spelling stays accepted for
# READING and blocked for WRITING — stopping the production of new divergence
# is what makes the debt shrink by itself.
LEVEL_NAMES = {
    "l2_coverage", "l3_load_bearing", "l4_adversarial_input",
    "bugfix_regression_red_at_base",
}
LEVEL_RENAMES = {
    "l2_external_coverage": "l2_coverage",
    "l3_diff_mutation": "l3_load_bearing",
    "bugfix_regression_red_on_base": "bugfix_regression_red_at_base",
}


# Why an item came back `unproven`
# (docs/spec/unproven-reasons-reach-the-builder.md).
UNPROVEN_REASONS = (
    "surviving-perturbation", "vacuous-test", "uncovered-line",
    "regression-green-at-base", "zero-tests-run", "other",
)


def unknown_levels(data) -> list:
    """(written name, canonical name or None) for each level outside the set."""
    levels = data.get("levels") if isinstance(data, dict) else None
    if not isinstance(levels, dict):
        return []
    return [(name, LEVEL_RENAMES.get(name))
            for name in levels if name not in LEVEL_NAMES]

# `n/a` on the adversarial-input level means "this diff exposes no NEW input
# surface". That is a claim the diff itself can refute: a changed class in an
# input-bearing module (controller, DTO, filter) is exactly a new input surface.
# Note this is deliberately NOT `external_observable` — that field says the
# behavior is visible from outside, not that the change accepts new input.
INPUT_MODULES = {"api-rest", "api", "rest", "api_rest"}


# Both proof directories count. `docs/proof/` is the destination the
# proof-reviewer is now locked to (see build-hex/hooks/path-lock.py), because
# `.claude/` is gitignored in the consuming projects and a verdict written there
# dies with the session's disposable worktree. `.claude/proof/` stays RECOGNIZED
# here on purpose: this hook is the gate that blocks a `verdict: proven` sitting
# next to an `assumed`/`skipped` level, and a gate that stops recognizing a path
# does not get stricter — it goes quiet. Every artifact already on disk lives
# under the old path, and anything still writing there (the ui gate, a stale
# plugin cache, a hand-written file) must keep being checked.
_PROOF_DIR_RE = re.compile(r"(?:^|/)(?:\.claude|docs)/proof/")


def is_proof_artifact(file_path: str) -> bool:
    p = file_path.replace(os.sep, "/")
    return bool(_PROOF_DIR_RE.search(p)) and p.endswith((".yaml", ".yml"))


def collect_statuses(node, out, path=""):
    """Recursively gather every `status:` value as a (dotted-path, value) pair.
    Using a real parse (when pyyaml is present) means block-scalar prose that
    merely mentions 'status: skipped' inside a results string is a STRING value,
    never traversed as a status key — so it can't cause a false block.

    The path is what lets the enum be checked PER LEVEL instead of globally:
    `n/a` is legitimate for the PIT and regression levels and, since this
    change, for L4 — but never for coverage or perturbation."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "status" and isinstance(v, str):
                out.append((path, v.strip().lower()))
            else:
                collect_statuses(v, out, f"{path}.{k}" if path else str(k))
    elif isinstance(node, list):
        for item in node:
            collect_statuses(item, out, path)


def unknown_statuses(pairs) -> list:
    """(path, value) pairs whose value is outside the level's closed enum.

    A path this table doesn't know falls back to the union of every legal
    status — so an invented level can't smuggle an invented value either.
    """
    bad = []
    for path, value in pairs:
        allowed = ALLOWED_STATUSES.get(f"{path}.status", KNOWN_STATUSES)
        if value not in allowed:
            bad.append((path or "levels", value, sorted(allowed)))
    return bad


def l4_na_violations(data) -> list:
    """Reasons an `l4_adversarial_input.status: n/a` must not stand.

    `n/a` is the honest encoding of "this diff opens no new input surface"
    (WEGO-1779, WEGO-1793), which is why the enum now offers it. But a
    self-declared n/a with nothing behind it is the same hole by another name,
    so it carries two mechanical conditions: a written justification, and a diff
    that doesn't contradict it.
    """
    levels = data.get("levels") if isinstance(data, dict) else None
    l4 = (levels or {}).get("l4_adversarial_input") if isinstance(levels, dict) else None
    if not isinstance(l4, dict):
        return []
    if str(l4.get("status", "")).strip().lower() != "n/a":
        return []

    out = []
    reason = l4.get("reason")
    if not isinstance(reason, str) or len(reason.strip()) < 15:
        out.append("falta `reason:` — n/a sem justificativa escrita não vale "
                   "(mínimo: por que o diff não abre superfície de entrada)")

    scope = data.get("scope") if isinstance(data, dict) else None
    classes = (scope or {}).get("changed_classes") if isinstance(scope, dict) else []
    if isinstance(classes, list):
        offenders = [str(c.get("class", "?")) for c in classes
                     if isinstance(c, dict)
                     and str(c.get("module", "")).strip().lower() in INPUT_MODULES]
        if offenders:
            out.append("o diff toca módulo de entrada (" + ", ".join(offenders) +
                       ") — isso É superfície de entrada nova; use clean/findings")
    return out


def double_offenders(data) -> list:
    """Changed classes whose covering test replaces THEM with a test double.

    The dominant false-green in this repo, found across four cards on
    2026-08-01: the test presented as end-to-end proof substitutes a double for
    the very class the card fixed, so production could be broken on purpose and
    the test stayed green. A double at the far boundary (the vendor) is normal
    and correct; a double standing in for the changed class means the proof
    measures the double.

    Returns a list of (class, double) for offenders, plus (class, None) for a
    changed class that never declared the field at all — explicit-null
    discipline, same as summary-nulls-gate: silence is not an answer.
    """
    scope = data.get("scope") if isinstance(data, dict) else None
    classes = (scope or {}).get("changed_classes") if isinstance(scope, dict) else None
    if not isinstance(classes, list):
        return []
    out = []
    for c in classes:
        if not isinstance(c, dict):
            continue
        name = str(c.get("class", "?"))
        if "substituted_by_double" not in c:
            out.append((name, None))
            continue
        v = c.get("substituted_by_double")
        if v is None:
            continue  # explicit null → declared clean
        s = str(v).strip().lower()
        if s in ("none", "no", "false", "n/a", "na", "~", ""):
            continue
        out.append((name, str(c.get("substituted_by_double")).strip()))
    return out


# Top-level keys that say "there is a waiver on the table". A PROPOSED waiver is
# a question to the owner (board-flow/bin/waivers.py `propor`), not proof: the
# artifact that carries it cannot declare `proven`.
WAIVER_KEYS = ("waiver_proposto", "dispensa_proposta", "waiver", "dispensa")


def has_waiver(data) -> bool:
    return isinstance(data, dict) and any(data.get(k) for k in WAIVER_KEYS)


# ── L2 coverage: measured by perturbation, or covered by an owner's waiver ─────
# Without a coverage tool `l2_coverage` was always `assumed`, so 28 of 33 items of
# run all/2026-11-21-1244 came back NEEDS-HUMAN even when every deliberate break
# turned a test red and even when the owner had already signed a waiver.
#   - `status: pass` + `technique: perturbation`: a line broken on purpose that
#     turned a test red WAS executed by that test; valid only with a passing
#     L3 perturbation and no `uncovered_lines`.
#   - `status: waived` + `waivers: [...]`: the owner's signed `nada-a-provar`
#     waiver holds for the file. The agent never waives; it only CITES, and this
#     guard checks the file on disk.
#
# INLINE TWIN of board-flow/bin/waivers.py (`load`, `expired`, `matches`, `_key`,
# `applicable`): importing across plugins is fragile across versioned cache dirs
# (same reason `_t_emit` is duplicated above). tests/test_proof_coverage_by_
# perturbation.py asserts the twin agrees with waivers.py; change both together.
WAIVER_DIR = ".claude/waivers"
WAIVER_NO_EFFECT = ("proposta", "recusada")
WAIVER_REQUIRED = ("motivo", "escopo", "razao", "autor", "criado_em", "revisit_trigger")
WAIVER_REASON = "nada-a-provar"


def _wkey(text) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def load_waivers(dirs) -> list:
    """Valid waivers (twin of waivers.load) from each directory; never raises."""
    found = []
    try:
        import yaml
    except Exception:
        return found
    for d in dirs:
        try:
            paths = sorted(glob.glob(os.path.join(str(d), "*.yaml")))
        except Exception:
            continue
        for path in paths:
            try:
                with open(path) as fh:
                    w = yaml.safe_load(fh)
            except Exception:
                continue
            if not isinstance(w, dict) or w.get("status") in WAIVER_NO_EFFECT:
                continue
            if any(not w.get(c) for c in WAIVER_REQUIRED):
                continue
            w["_path"] = path
            found.append(w)
    return found


def _waiver_expired(w, today=None) -> bool:
    """Twin of waivers.expired: by DATE inside `revisit_trigger` only."""
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", str(w.get("revisit_trigger") or ""))
    if not m:
        return False
    return (today or date.today()).isoformat() > m.group(0)


def applicable_waiver(waivers, scope, today=None, reason=WAIVER_REASON):
    """Twin of waivers.applicable(waivers, reason, scope)."""
    for w in waivers:
        if (w.get("motivo") == reason
                and _wkey(str(w.get("escopo"))) == _wkey(scope)
                and not _waiver_expired(w, today)):
            return w
    return None


def artifact_root(file_path: str, cwd: str) -> str:
    """The directory holding the artifact's `docs/proof` or `.claude/proof`;
    a relative `file_path` resolves against `cwd`."""
    p = file_path.replace(os.sep, "/")
    m = _PROOF_DIR_RE.search(p)
    root = ""
    if m:
        root = p[:m.start()]
        if not root and p.startswith("/"):
            root = "/"
    if root and not os.path.isabs(root):
        root = os.path.join(cwd, root)
    return root or cwd


def waiver_dirs(file_path: str, cwd: str) -> list:
    """`<root>/.claude/waivers` plus the main clone's. The root is
    `artifact_root`. Consuming projects gitignore `.claude/`, so in a linked
    worktree the waivers exist only in the main clone. Never raises."""
    dirs = []
    try:
        root = artifact_root(file_path, cwd)
        dirs.append(Path(root) / WAIVER_DIR)
        try:
            import subprocess
            out = subprocess.run(
                ["git", "-C", root, "rev-parse", "--path-format=absolute",
                 "--git-common-dir"], capture_output=True, text=True, timeout=5)
            common = out.stdout.strip() if out.returncode == 0 else ""
            if common.endswith("/.git"):
                dirs.append(Path(common).parent / WAIVER_DIR)
        except Exception:
            pass
    except Exception:
        pass
    seen, uniq = set(), []
    for d in dirs:
        k = str(d)
        if k not in seen:
            seen.add(k)
            uniq.append(d)
    return uniq


def l2_facts(data):
    """(status, technique, uncovered, perturbation_passes, to_cover) from the
    parsed artifact, or None when there is no l2_coverage mapping."""
    levels = data.get("levels") if isinstance(data, dict) else None
    if not isinstance(levels, dict) or not isinstance(levels.get("l2_coverage"), dict):
        return None
    l2 = levels["l2_coverage"]
    status = str(l2.get("status", "")).strip().lower()
    technique = str(l2.get("technique", "")).strip().lower()
    raw = l2.get("uncovered_lines")
    if isinstance(raw, list):
        uncovered = [str(u).strip() for u in raw if str(u).strip()]
    elif raw is None or raw == "":
        uncovered = []
    else:  # a string or any other non-null value is NOT empty
        uncovered = [str(raw).strip() or str(raw)]
    l3 = levels.get("l3_load_bearing")
    pert = l3.get("perturbation") if isinstance(l3, dict) else None
    pert_ok = (isinstance(pert, dict)
               and str(pert.get("status", "")).strip().lower() == "pass")
    if uncovered:
        to_cover = sorted({u.rsplit(":", 1)[0].strip() if ":" in u else u for u in uncovered})
    else:
        scope = data.get("scope")
        classes = scope.get("changed_classes") if isinstance(scope, dict) else None
        to_cover = sorted({str(c.get("class")).strip() for c in classes
                           if isinstance(c, dict) and c.get("class")}
                          ) if isinstance(classes, list) else []
    return status, technique, uncovered, pert_ok, to_cover


# ── L4 adversarial input: findings whose destination the owner signed ─────────
# `findings` meant NEEDS-HUMAN forever, even after the owner decided where each
# finding goes (fb-20261212-1: CLI-WEGO, 8 findings, 5 to the queue, 3 accepted),
# so construction mode never closed. `status: waived` lets the proof close when
# EVERY finding has an `id`, a `destination`, and an owner-signed waiver with
# `motivo: achado-decidido` and `escopo: <finding id>`. The agent only cites.
L4_WAIVER_REASON = "achado-decidido"


def l4_facts(data):
    """(status, findings list, [ids without signed decision], [ids/indexes with
    no destination], [indexes with no id]) or None without an L4 mapping. The
    signed-decision list is filled later, once waivers are loaded."""
    levels = data.get("levels") if isinstance(data, dict) else None
    l4 = levels.get("l4_adversarial_input") if isinstance(levels, dict) else None
    if not isinstance(l4, dict):
        return None
    status = str(l4.get("status", "")).strip().lower()
    raw = l4.get("findings")
    findings = raw if isinstance(raw, list) else ([] if raw in (None, "") else [raw])
    no_id, no_dest, ids = [], [], []
    for n, f in enumerate(findings, 1):
        fid = str(f.get("id") or "").strip() if isinstance(f, dict) else ""
        if not fid:
            no_id.append(f"#{n}")
            continue
        ids.append(fid)
        if not str(f.get("destination") or "").strip():
            no_dest.append(fid)
    return status, ids, no_id, no_dest


# ── proof_level: none — the diff must have nothing to prove ───────────────────
# docs/spec/proof-proportional-to-risk.md, CS-7.
#
# INLINE TWIN of common/bin/cepa-queue (`PROMPT_DIRS`, `PROMPT_NAMES`,
# `is_plain_markdown`, `one_line`, `classify_proof_level`): no cross-plugin
# import, as with the waivers above. tests/test_proof_level_guard.py runs both
# over one table of paths; change both together.

PROOF_LEVELS = ("none", "full")
# A top-level `proof_level:` in a file that could not be read as YAML.
_PROOF_LEVEL_LINE_RE = re.compile(r"""^["']?proof_level["']?\s*:([^#]*)""")


def proof_level_lines(content):
    """The written value of each such line, without comment and quotes."""
    for line in content.lstrip("\ufeff").splitlines():
        m = _PROOF_LEVEL_LINE_RE.match(line)
        if m:
            yield m.group(1).strip().strip("\"'").strip()


def unknown_proof_level(content, fallback):
    """The `proof_level` as text when it is not an accepted value, else None.
    A list or a mapping is only named: aliases can make its text huge. No field
    is not a value and a YAML null reads as `none`. Unreadable YAML: only a plain
    word counts, odd forms are left to `proof_level_problem`."""
    if fallback:
        for value in proof_level_lines(content):
            if re.fullmatch(r"[\w-]+", value) \
                    and value.lower() not in (*PROOF_LEVELS, "null"):
                return value
        return None
    import yaml
    data = yaml.safe_load(content)
    if "proof_level" not in data:
        return None
    value = data["proof_level"]
    if isinstance(value, (list, dict, set, tuple)):
        return f"<{type(value).__name__}>"
    try:
        text = str(value)
    except Exception as exc:  # an exit 1 would not block: refuse
        return f"<unprintable value, {type(exc).__name__}>"
    return None if text.strip().lower() in PROOF_LEVELS else text


PROMPT_DIRS = ("agents", "skills", "commands")
PROMPT_NAMES = ("claude.md", "claude.local.md", "agents.md", "gemini.md")


def is_plain_markdown(path):
    """True for a `.md` under the top-level `docs/`, at the repo root, or named
    `README.md`, that is not a prompt. Unknown markdown counts as a prompt.
    Denials ignore case: macOS loads `claude.md` as `CLAUDE.md`."""
    *dirs, name = path.split("/")
    if not path.endswith(".md"):
        return False
    if not (dirs[:1] in ([], ["docs"]) or name == "README.md"):
        return False
    name = name.casefold()
    return (name not in PROMPT_NAMES and not name.endswith("-topology.md")
            and not {*PROMPT_DIRS, ".claude"}.intersection(
                d.casefold() for d in dirs))


def one_line(path):
    """`path` with every non-printable character escaped (`\\n`, `\\x1b`)."""
    return "".join(c if c.isprintable() else c.encode("unicode_escape").decode()
                   for c in path)


def cut_line(text):
    """`text` from an artifact, cut at 80 characters and then escaped."""
    return one_line(text[:80] + "..." if len(text) > 80 else text)


def classify_proof_level(files):
    """`(level, reason)` for the list of files of a diff: `none` or `full`
    (empty is `full`). The reason cites the first file that asks for the proof;
    it is None when no file does."""
    culprits = [f for f in files if not is_plain_markdown(f)]
    if not culprits:
        return ("none" if files else "full"), None
    more = f" (and {len(culprits) - 1} more)" if len(culprits) > 1 else ""
    return "full", f"not-plain-markdown: {one_line(culprits[0])}{more}"


def proof_level_problem(content, fallback, file_path, cwd):
    """Why a `proven` artifact cannot stand on `proof_level: none`, or None when
    it does not declare `none` or the recorded diff is all plain markdown. Only
    the recorded range is judged; uncommitted work and submodule config are
    `cepa queue proof-level`'s job."""
    if fallback:
        for value in proof_level_lines(content):
            if not re.fullmatch(r"[\w-]+", value) \
                    or value.lower() in ("none", "null"):
                return ("the file could not be read as YAML, so the diff could "
                        "not be verified")
        return None
    import yaml
    data = yaml.safe_load(content)
    if "proof_level" not in data \
            or str(data["proof_level"]).strip().lower() != "none":
        return None

    import subprocess
    root = artifact_root(file_path, cwd)

    def git(*args):
        return subprocess.run(["git", "-C", root, *args], capture_output=True,
                              text=True, timeout=15)

    ids = []
    for field in ("base_commit", "head_commit"):
        rev = data.get(field)
        if rev is None:
            return f"`{field}` is missing from the file"
        p = git("rev-parse", "--verify", "--quiet", "--end-of-options",
                f"{rev}^{{commit}}")
        if p.returncode != 0:
            why = p.stderr.strip() or "unknown commit"
            return (f"git in {one_line(root)} cannot resolve {field} "
                    f"`{one_line(str(rev))}`: {one_line(why)}")
        ids.append(p.stdout.strip())
    try:
        p = git("diff", "--name-only", "--no-renames", "--no-relative", "-z",
                "--ignore-submodules=none", "--end-of-options",
                f"{ids[0]}..{ids[1]}", "--")
    except UnicodeDecodeError:
        return "a file name in the diff is not valid UTF-8"
    if p.returncode != 0:
        return f"git diff failed: {one_line(p.stderr.strip())}"
    files = [f for f in p.stdout.split("\0") if f]
    if not files:
        return "the diff base_commit..head_commit is empty"
    level, reason = classify_proof_level(files)
    if level != "none":
        return f"the diff base_commit..head_commit has something to prove: {reason}"
    return None


# ── the mechanical mutation: every break it did not kill has to be treated ───
# docs/spec/mechanical-mutation-before-the-agent.md, CS-10 and CS-11. `cepa
# mutate` writes `docs/proof/<item>.mutants.yaml`; an artifact that cites it needs
# that file, unedited and for its own head, and a `proven` answers, in the
# perturbation results, for each `mutants` entry that is not `killed` (by `id`)
# and each `not_mutated` entry (it has no id: `file:line` or `file:first-last`).
_MECHANICAL_LINE_RE = re.compile(r"""technique["']?\s*:[^\n#]*mechanical""",
                                 re.IGNORECASE)


def strings_of(value):
    """Every string in a parsed value, keys included. Each container is visited
    once: with aliases the value can be huge when expanded."""
    stack, seen = [value], set()
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            yield item
        elif isinstance(item, (dict, list)) and id(item) not in seen:
            seen.add(id(item))
            stack.extend(item)
            if isinstance(item, dict):
                stack.extend(item.values())


def mechanical_results(data):
    """The text of the perturbation results when the artifact cites the
    mechanical mutation (a `technique` with `mechanical` in it), else None."""
    def mapping(value):
        return value if isinstance(value, dict) else {}

    l3 = mapping(mapping(mapping(data).get("levels")).get("l3_load_bearing"))
    perturbation = mapping(l3.get("perturbation"))
    techniques = [m.get("technique") for m in (mapping(data), l3, perturbation)]
    if not any("mechanical" in s.lower() for s in strings_of(techniques)):
        return None
    return "\n".join(strings_of(perturbation.get("results")))


def cites_id(text, ident):
    """`M3` is not cited by `M30`, `M13` or `xM3`."""
    return re.search(rf"(?<!\w){re.escape(ident)}(?!\w)", text) is not None


def cites_line(text, path, line):
    """`path:line`, or a `path:first-last` that holds it; `path` whole, so
    `lib/x.py` is not cited through `other/lib/x.py`."""
    pattern = rf"(?<![\w./-]){re.escape(path)}:(\d+)(?:-(\d+))?(?!\w)"
    return any(int(m[1]) <= line <= int(m[2] or m[1])
               for m in re.finditer(pattern, text))


def untreated(result, text):
    """The entries of the parsed mutants file that `text` does not cite, one
    message line each. Raises ValueError when the file is not what `cepa mutate`
    writes: what cannot be judged is not accepted."""
    if not isinstance(result, dict) \
            or not isinstance(result.get("mutants"), list) \
            or not isinstance(result.get("not_mutated"), list):
        raise ValueError("no `mutants` and `not_mutated` lists")
    out = []
    for m in result["mutants"]:
        if not (isinstance(m, dict) and isinstance(m.get("id"), str) and m["id"]
                and isinstance(m.get("state"), str)):
            raise ValueError("a `mutants` entry without `id` or `state`")
        if m["state"] != "killed" and not cites_id(text, m["id"]):
            out.append(f"{one_line(m['id'])} ({one_line(m['state'])} "
                       f"{one_line(str(m.get('file')))}:"
                       f"{one_line(str(m.get('line')))})")
    for e in result["not_mutated"]:
        if not (isinstance(e, dict) and isinstance(e.get("file"), str)
                and isinstance(e.get("line"), int)):
            raise ValueError("a `not_mutated` entry without `file` or `line`")
        if not cites_line(text, e["file"], e["line"]):
            out.append(f"{one_line(e['file'])}:{e['line']} (not mutated: "
                       f"{one_line(str(e.get('reason')))})")
    return out


def mutants_path(file_path, cwd):
    return Path(artifact_root(file_path, cwd), "docs", "proof",
                f"{Path(file_path).stem}.mutants.yaml")


def head_commit_of(document):
    """The `head_commit` of a YAML mapping as it is written, or "". Read with
    `BaseLoader`: an abbreviated id such as `0123456` or `1234e56` is a number to
    `safe_load`."""
    import yaml
    value = yaml.load(document, Loader=yaml.BaseLoader).get("head_commit")
    return value if isinstance(value, str) else ""


def result_problem(content, fallback, file_path, cwd):
    """(ledger tag, message) when the artifact cites the mechanical mutation and
    `<item>.mutants.yaml` is not the result for it, else None (CS-11)."""
    item = one_line(Path(file_path).stem)
    again = (f"  Run `cepa mutate {item}` again; never edit that file by hand. If "
             f"the command refuses, do the breaks by hand and write "
             f"`technique: perturbation`.")
    try:
        path = mutants_path(file_path, cwd)
        cites = f"cites the mechanical mutation, but {one_line(str(path))}"
        if fallback:
            if not _MECHANICAL_LINE_RE.search(content):
                return None
            return ("mutants_unreadable",
                    f"cites the mechanical mutation but could not be read as YAML, "
                    f"so {one_line(str(path))} could not be checked against it.\n"
                    f"  Fix the YAML and write the file again.")
        import yaml
        if mechanical_results(yaml.safe_load(content)) is None:
            return None
        if not path.exists():
            return ("mutants_missing", f"{cites} does not exist.\n{again}")
        raw = path.read_bytes()
        # The rule of `cepa mutate`, restated: this plugin imports nothing from
        # common/. Bytes, so a changed line ending counts as an edit.
        body, _, digest = raw.rpartition(b"\ndigest: sha256:")
        if digest != hashlib.sha256(body + b"\n").hexdigest().encode() + b"\n":
            return ("mutants_digest_mismatch",
                    f"{cites} was not left as `cepa mutate` wrote it: its last line "
                    f"is not the `digest` of the text above it.\n{again}")
        written, proven = head_commit_of(raw), head_commit_of(content)
        if len(proven) < 7 or not written.startswith(proven):
            return ("mutants_head_mismatch",
                    f"{cites} is the result for head_commit `{cut_line(written)}`, "
                    f"and the proof's head_commit is `{cut_line(proven)}` (it takes "
                    f"at least 7 characters of that id).\n{again}")
    except Exception as exc:  # an exit 1 would not block: refuse
        cause = " ".join(f"{type(exc).__name__}: {exc}".split())
        return ("mutants_unreadable",
                f"{cites} could not be checked ({cut_line(cause)}).\n{again}")
    return None


def mutants_problem(content, fallback, file_path, cwd):
    """(ledger tag, message) when a `proven` artifact cites the mechanical
    mutation and leaves part of `<item>.mutants.yaml` untreated, else None.
    `result_problem` has already refused a missing or mismatched file."""
    if fallback:
        return None
    path = mutants_path(file_path, cwd)
    import yaml
    text = mechanical_results(yaml.safe_load(content))
    if text is None:
        return None
    try:
        missing = untreated(yaml.safe_load(path.read_text(encoding="utf-8")), text)
    except Exception as exc:  # an exit 1 would not block: refuse
        cause = " ".join(f"{type(exc).__name__}: {exc}".split())
        return ("mutants_unreadable",
                f"cites the mechanical mutation, but {one_line(str(path))} could "
                f"not be checked ({cut_line(cause)}).\n"
                f"  Run `cepa mutate` again; do not edit that file by hand.")
    if not missing:
        return None
    listed = "".join(f"    - {m}\n" for m in missing)
    return ("mutants_not_treated",
            f"declares verdict: proven with the mechanical mutation, but "
            f"{one_line(str(path))} has entries that "
            f"levels.l3_load_bearing.perturbation.results does not cite:\n{listed}"
            f"  Treat each one (a manual break that turns a test red, or why the "
            f"break changes no behavior) and cite it there: a break by its id "
            f"(`M3`), a line with no break as `file:line` or `file:first-last`.")


def ledger_level(content, fallback):
    """The `level` of the telemetry event: `full` without the field, `none` for a
    null or empty one, None (no `level`) for any value that is not accepted, so
    its raw text never reaches the ledger. Unreadable YAML: the last such line
    wins. Never raises: it must not change what the guard decides."""
    try:
        if fallback:
            written = list(proof_level_lines(content))
            value = written[-1] if written else "full"
        else:
            import yaml
            value = yaml.safe_load(content).get("proof_level", "full")
        if value is None:
            return "none"
        if not isinstance(value, str):
            return None
        if fallback and value.lower() in ("", "null", "~"):
            return "none"
        value = value.strip().lower()
        return value if value in PROOF_LEVELS else None
    except Exception:
        return None


def _warn_no_yaml(exc) -> None:
    """One stderr line when the plugin's vendored PyYAML cannot load
    (docs/spec/cepa-roda-sem-pyyaml-instalado.md, CS-4). Never raises."""
    try:
        name = os.path.splitext(os.path.basename(sys.argv[0] or ""))[0] or "proof-verdict-guard"
        vendor = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "_vendor", "yaml")
        why = " ".join(f"{type(exc).__name__}: {exc}".split())
        print(f"[{name}] could not load PyYAML ({why}); expected the plugin's copy at "
              f"{vendor}. Carrying on the way it always does.", file=sys.stderr)
    except Exception:  # noqa: BLE001
        pass


def parse_with_yaml(content: str):
    """Return (verdict, [(path, status)], [doubles], [l4 n/a violations],
    [levels with a name outside the closed set], proposed waiver?).
    Raises if invalid."""
    try:
        import yaml  # noqa: deferred so absence falls back instead of crashing
    except ImportError as exc:
        _warn_no_yaml(exc)
        raise
    data = yaml.safe_load(content)
    if not isinstance(data, dict):
        raise ValueError("proof artifact is not a YAML mapping")
    verdict = data.get("verdict")
    statuses: list = []
    collect_statuses(data.get("levels", {}), statuses)
    return (verdict, statuses, double_offenders(data),
            l4_na_violations(data), unknown_levels(data), has_waiver(data))


def parse_with_lines(content: str):
    """Fallback parse (no pyyaml). Top-level `verdict:` and any indented
    `status:`. Caveat: an indented `status:` buried inside a block scalar would
    be picked up too — but that only ever ADDS a forbidding status, and the hook
    acts only when the verdict is already `proven`, so the bias is toward
    blocking an over-claimed artifact, never toward a false `proven`."""
    verdict = None
    waiver = False
    statuses: list = []
    for line in content.lstrip("\ufeff").splitlines():
        if re.match(r"^(waiver_proposto|dispensa_proposta|waiver|dispensa):\s*\S",
                    line):
            waiver = True
            continue
        m = re.match(r"^verdict:\s*([^\s#]+)", line)
        if m:
            verdict = m.group(1).strip().strip("\"'")
            continue
        m = re.match(r"^\s+status:\s*([^\s#]+)", line)
        if m:
            statuses.append(("", m.group(1).strip().strip("\"'").lower()))
    # The line parser cannot see `scope.changed_classes` structure, so it
    # reports no double offenders — biased toward allowing, like the rest
    # of this fallback. The one thing it must NOT wave through is an `n/a`,
    # whose justification lives in exactly the structure it can't read.
    na = [p for p, v in statuses if v == "n/a"] if statuses else []
    violations = (["o artefato não pôde ser lido como YAML, então a "
                   "justificativa do `n/a` não pôde ser verificada"]
                  if na else [])
    # without pyyaml the level names cannot be seen: fail open, like the rest
    # of this fallback.
    return verdict, statuses, [], violations, [], waiver


# ── `unproven_reasons`, and the files that cannot be read ─────────────────────
# Without PyYAML nobody can say what an arbitrary file means, or whether it is
# valid YAML at all. So an `unproven` is never accepted there: nothing could tell
# that its reasons are what they look like. For `proven` and `needs-human` the
# accepted shape is a closed list: whatever is not on it is refused, never
# guessed at. Only spaces separate tokens: PyYAML rejects a tab there.
_ODD_CHARS_RE = re.compile(
    "[\\x00-\\x08\\x0b\\x0c\\x0e-\\x1f\\x7f-\\x9f\\u2028\\u2029\\ufeff]")
_TOP_KEY_RE = re.compile(r"[A-Za-z_][\w-]*:(?: |$)")
_VERDICT_LINE_RE = re.compile(
    r"""verdict: +(["']?)(proven|needs-human)\1(?: +#.*)?""",
    re.IGNORECASE | re.ASCII)
# a lone CR ends a line too: `cepa prove` reads with universal newlines
_COLUMN_0_VERDICT_RE = re.compile(r"(?<![^\r\n])verdict:")
# what `cepa prove` and `cepa queue` (the `VERDICT_RE` of each) read as
# `unproven`: their `\s*` crosses the line break, so an empty `verdict:` above an
# `unproven:` key counts
_READ_AS_UNPROVEN_RE = re.compile(
    r"""(?<![^\r\n])verdict:\s*['"]?unproven""", re.IGNORECASE)


def _is_noise(line):
    """A blank or comment-only line."""
    text = line.lstrip(" ")
    return not text or text.startswith("#")


def shape_problem(content):
    """Why the file is not in the canonical shape, or None. Used only when PyYAML
    cannot load."""
    content = content.lstrip("\ufeff")
    if _ODD_CHARS_RE.search(content):
        return "it has a control character or an unusual line break"
    lines = [line.rstrip(" ") for line in re.split(r"\r\n|\r|\n", content)]
    started = False
    for n, line in enumerate(lines, 1):
        if not line or line[0] in " #" or (line == "---" and not started):
            continue
        if _TOP_KEY_RE.match(line):
            started = True
        elif not (line == "-" or line.startswith("- ")):
            return f"line {n} is not a plain `key:`, a `- ` item or a comment"
    first = next((line for line in lines if not _is_noise(line) and line != "---"), "")
    if not _TOP_KEY_RE.match(first):
        return "the first content line is not a plain `key:` at column 0"
    found = [i for i, line in enumerate(lines) if line.startswith("verdict:")]
    if len(found) != 1:
        return f"it has {len(found)} `verdict:` lines at column 0, not one"
    if not _VERDICT_LINE_RE.fullmatch(lines[found[0]]):
        return "the `verdict:` value is not proven or needs-human"
    # An indented line below, even after a blank one, is more of the verdict's
    # text. A comment in between makes it invalid YAML: refused too.
    after = next((line for line in lines[found[0] + 1:] if not _is_noise(line)),
                 None)
    if after is not None and not _TOP_KEY_RE.match(after):
        return "the line below `verdict:` is not a plain `key:` at column 0"
    return None


def says_unproven(value):
    """True when the parsed `verdict` holds the word `unproven`, any case. Walks
    the value and visits each container once: with aliases, `str(value)` can be
    huge."""
    stack, seen = [value], set()
    while stack:
        item = stack.pop()
        if isinstance(item, (str, bytes)):
            if "unproven" in str(item).lower():
                return True
        elif isinstance(item, (dict, list, tuple, set)) and id(item) not in seen:
            seen.add(id(item))
            stack.extend(item)
            if isinstance(item, dict):
                stack.extend(item.values())
    return False


def reasons_refusal(content, declared, parse_error):
    """(ledger tag, message) when the file must be refused for its reasons or
    for being unreadable, else None. `parse_error` is what `parse_with_yaml`
    raised, or None when the file was read."""
    how = ("Add a top-level list right below `verdict:` with every reason that "
           "applies, e.g.\n"
           "  `unproven_reasons: [surviving-perturbation]`.\n"
           f"  Accepted values: {', '.join(UNPROVEN_REASONS)}.")
    on_proven = ("declares verdict: proven and carries `unproven_reasons`, the "
                 "field that says why a proof was refused.\n"
                 "  A `proven` file must not carry it: remove the field or, if "
                 "the proof was in fact refused, write `verdict: unproven`.")
    if parse_error is None:
        import yaml
        data = yaml.safe_load(content)
        # `cepa prove` reads the first `verdict:` at column 0, PyYAML the last
        # `verdict` key. So one key, and no such line elsewhere (quoted text and
        # `{...}` can reach column 0). Keys are compared on the nodes: every
        # spelling counts, a nested one does not.
        keys = [k.start_mark.index for k, _ in yaml.compose(content).value
                if k.value == "verdict"]
        if len(keys) > 1 or any(m.start() not in keys
                                for m in _COLUMN_0_VERDICT_RE.finditer(content)):
            return ("unreadable_proof",
                    "has more than one `verdict:` (a repeated key, or a line "
                    "starting with it inside a quoted text or a `{...}` value)."
                    "\n  Keep one, the top-level key, and write the file again. "
                    f"For `unproven`: {how}")
        # any value counts, a nested key is not the field (CS-8)
        if declared == "proven" and "unproven_reasons" in data:
            return ("reasons_on_proven", on_proven)
        if not (says_unproven(data.get("verdict"))
                or _READ_AS_UNPROVEN_RE.search(content)):
            return None
        reasons = data.get("unproven_reasons")
        if isinstance(reasons, list) and reasons \
                and all(isinstance(r, str) and r.strip() for r in reasons):
            unknown = [r for r in reasons if r not in UNPROVEN_REASONS]
            if unknown:
                named = ", ".join(f"`{cut_line(r)}`" for r in unknown)
                return ("unknown_unproven_reason",
                        f"has values in `unproven_reasons` outside the "
                        f"vocabulary: {named}.\n"
                        f"  Accepted values: {', '.join(UNPROVEN_REASONS)}.")
            text = data.get("unproven_reason_text")
            if "other" in reasons \
                    and not (isinstance(text, str) and text.strip()):
                return ("other_without_reason_text",
                        "lists `other` in `unproven_reasons` without "
                        "`unproven_reason_text`.\n"
                        "  Add a top-level `unproven_reason_text:` with a text "
                        "saying what the reason is.")
            return None
        return ("unproven_without_reasons",
                f"declares verdict: unproven without `unproven_reasons`.\n  {how}")
    try:
        import yaml  # noqa: F401  (only asking whether it loads)
    except Exception:  # noqa: BLE001
        problem = shape_problem(content)
        restore = "the plugin's `_vendor/yaml` copy (reinstall the plugin)"
        if problem is None:
            # the canonical shape has one verdict line, the one `declared` read
            if declared == "proven" and re.search(
                    r"(?<![^\r\n])unproven_reasons:",
                    content.lstrip("\ufeff")):
                return ("reasons_on_proven",
                        f"{on_proven}\n  An `unproven` is only accepted once "
                        f"you restore {restore}: PyYAML could not load.")
            return None
        # As with invalid YAML below: the line read as the verdict may not be
        # the whole verdict, so any mention of the word counts.
        if "unproven" in content.lower():
            return ("unreadable_proof",
                    f"declares verdict: unproven but PyYAML could not load, so "
                    f"the file cannot be checked.\n"
                    f"  Restore {restore} and write the file again; do not "
                    f"change the verdict to get through.\n  {how}")
        return ("unreadable_proof",
                f"cannot be checked: PyYAML could not load and {problem}.\n"
                f"  Standard form: plain `key: value` lines at column 0 and one "
                f"`verdict:` line (proven or needs-human). An `unproven` cannot "
                f"be checked until you restore {restore}.\n"
                f"  For `unproven`: {how}")
    # An unreadable file has no reliable structure: the line read as the verdict
    # may not be the one the author meant, so any mention of the word refuses.
    if declared in ("proven", "needs-human") \
            and "unproven" not in content.lower():
        return None
    cause = " ".join(f"{type(parse_error).__name__}: {parse_error}".split())
    return ("unreadable_proof",
            f"could not be read as YAML ({cut_line(cause)}).\n"
            f"  Fix the YAML and write the file again. For `unproven`: {how}")


def main():
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        sys.exit(0)

    # Only Write carries the full artifact content needed to recompute the
    # verdict. An Edit/MultiEdit fragment can't be validated in isolation —
    # fail open; the agent's authoring path writes the whole file via Write.
    if payload.get("tool_name") != "Write":
        sys.exit(0)

    tool_input = payload.get("tool_input") or {}
    file_path = tool_input.get("file_path", "")
    if not file_path or not is_proof_artifact(file_path):
        sys.exit(0)

    content = tool_input.get("content")
    ui = Path(file_path).name.startswith("ui-")
    if not isinstance(content, str) or (ui and not content.strip()):
        sys.exit(0)

    fallback, parse_error = False, None
    try:
        (verdict, statuses, doubles, na_violations, bad_levels,
         waiver) = parse_with_yaml(content)
    except Exception as exc:
        fallback, parse_error = True, exc
        try:
            (verdict, statuses, doubles, na_violations, bad_levels,
             waiver) = parse_with_lines(content)
        except Exception:
            sys.exit(0)  # can't understand it → never block

    card = Path(file_path).stem
    hook_cwd = payload.get("cwd") or os.getcwd()
    declared = verdict.strip().lower() if isinstance(verdict, str) else "?"
    level = ledger_level(content, fallback)

    def emit_verdict(**fields):
        if level:
            fields["level"] = level
        if fields.get("blocked"):  # every refusal here carries a tag
            fields["refused_file"] = keep_refused(card, content)
        _t_emit("proof_verdict", cwd=hook_cwd, card=card, **fields)

    # A level name outside the closed set blocks under ANY verdict: the point is
    # to stop generating new divergent spelling, and a `needs-human` written
    # with the old spelling poisons the reading just the same.
    if bad_levels:
        lines = "".join(
            f"    - {written}" + (f"  → escreva `{canonical}`\n" if canonical
                                  else "  (nível que o esquema não conhece)\n")
            for written, canonical in bad_levels)
        print(
            f"[build-hex proof-verdict-guard] BLOCKED: {file_path} usa nome de "
            f"nível fora do conjunto fechado:\n{lines}"
            f"  Os níveis são: {', '.join(sorted(LEVEL_NAMES))}.\n"
            f"  A grafia antiga segue LIDA por quem consome os artefatos, mas não\n"
            f"  pode ser escrita de novo: duas grafias para o mesmo nível fizeram o\n"
            f"  classificador de motivos errar 7 de 33 cards, entre eles o WEGO-1698.",
            file=sys.stderr,
        )
        emit_verdict(verdict=declared, blocked="unknown_level_name")
        sys.exit(2)

    # L2 coverage rules (perturbation / waiver). Under ANY verdict, like the level
    # names: they stop the same question from being asked again.
    facts = None
    if not fallback:
        try:
            import yaml
            facts = l2_facts(yaml.safe_load(content))
        except Exception:
            facts = None
    if facts:
        l2_status, technique, uncovered, pert_ok, to_cover = facts
        wvs = []
        if l2_status in ("assumed", "waived") and to_cover:
            wvs = load_waivers(waiver_dirs(file_path, hook_cwd))
        missing = [f for f in to_cover if not applicable_waiver(wvs, f)]

        def l2_block(tag, body):
            print(f"[build-hex proof-verdict-guard] BLOCKED: {file_path} "
                  f"(verdict: {declared}) l2_coverage: {body}", file=sys.stderr)
            emit_verdict(verdict=declared, blocked=tag)
            sys.exit(2)

        if l2_status == "assumed" and pert_ok and not uncovered:
            l2_block("l2_assumed_but_perturbed",
                     "`status: assumed` sits next to a passing "
                     "l3_load_bearing.perturbation and an empty `uncovered_lines`. "
                     "The perturbation already measured coverage: a changed line "
                     "broken on purpose that turned a test red was executed by it.\n"
                     "  Write `status: pass` + `technique: perturbation` with the "
                     "killed perturbations in `run:`, OR list in `uncovered_lines` "
                     "(\"<file>:<lines>\") the changed hunks no perturbation broke "
                     "and keep `assumed`.")
        if l2_status == "assumed" and to_cover and not missing:
            l2_block("l2_assumed_but_waived",
                     "`status: assumed`, but the owner already signed a "
                     "`nada-a-provar` waiver for every file concerned ("
                     + ", ".join(to_cover) + ").\n"
                     "  Write `status: waived` and cite the waiver paths in "
                     "`waivers:` (e.g. `.claude/waivers/nada-a-provar--<scope>.yaml`). "
                     "The owner already answered for these files; do not ask again.")
        if l2_status == "waived" and not to_cover:
            l2_block("l2_waived_unbacked",
                     "`status: waived` but there is no file to cover (no "
                     "`uncovered_lines`, no `scope.changed_classes`). Nothing to "
                     "waive: write `pass` (technique: perturbation) or `assumed`.")
        if l2_status == "waived" and uncovered and not pert_ok:
            l2_block("l2_waived_unbacked",
                     "`status: waived` with a non-empty `uncovered_lines`, but "
                     "l3_load_bearing.perturbation.status is not `pass`. The files "
                     "outside `uncovered_lines` are claimed covered by perturbation, "
                     "but the perturbation did not pass.\n"
                     "  Either leave `uncovered_lines` empty so every changed class "
                     "needs a signed waiver, or write `status: assumed`.")
        if l2_status == "waived" and missing:
            l2_block("l2_waived_unbacked",
                     "`status: waived` but no owner-signed waiver covers: "
                     + ", ".join(missing) + ".\n"
                     "  A waiver needs `motivo: nada-a-provar`, an `escopo` matching "
                     "the file, every required field (autor, criado_em, "
                     "revisit_trigger, ...), no `status: proposta`/`recusada` and an "
                     "unexpired date in `.claude/waivers/`. A proposal or a refusal "
                     "does not count; a `waived` with no signed waiver is the agent "
                     "waiving on its own. Write `status: assumed` (and propose with "
                     "`waivers.propose` in an autonomous run).")

    # L4 rules (owner-decided findings). Under ANY verdict, like L2.
    l4 = None
    if not fallback:
        try:
            import yaml
            l4 = l4_facts(yaml.safe_load(content))
        except Exception:
            l4 = None
    if l4 and l4[0] in ("findings", "waived"):
        l4_status, ids, no_id, no_dest = l4
        l4_wvs = load_waivers(waiver_dirs(file_path, hook_cwd)) if ids else []
        unsigned = [i for i in ids
                    if not applicable_waiver(l4_wvs, i, reason=L4_WAIVER_REASON)]

        def l4_block(tag, body):
            print(f"[build-hex proof-verdict-guard] BLOCKED: {file_path} "
                  f"(verdict: {declared}) l4_adversarial_input: {body}",
                  file=sys.stderr)
            emit_verdict(verdict=declared, blocked=tag)
            sys.exit(2)

        if l4_status == "findings" and ids and not no_id and not no_dest \
                and not unsigned and len({_wkey(i) for i in ids}) == len(ids):
            l4_block("l4_findings_but_decided",
                     "`status: findings`, but the owner already signed the "
                     "destination of every finding (" + ", ".join(ids) + ").\n"
                     "  Write `status: waived` and cite the decisions in "
                     "`waivers:` (`.claude/waivers/achado-decidido--<id>.yaml`). "
                     "The owner already answered; do not ask again.")
        if l4_status == "waived":
            if not ids and not no_id:
                l4_block("l4_waived_unbacked",
                         "`status: waived` with no findings. Nothing to waive: "
                         "write `clean`.")
            problems = []
            # compared by the matching key: ids that differ only in case or
            # punctuation would be covered by ONE signature.
            keys = [_wkey(i) for i in ids]
            repeated = sorted({i for i, k in zip(ids, keys) if keys.count(k) > 1})
            if repeated:
                problems.append("repeated finding ids (" + ", ".join(repeated)
                                + "): each finding needs its own decision")
            if no_id:
                problems.append("findings without `id` (" + ", ".join(no_id)
                                + "): a decision matches a finding by its id")
            if no_dest:
                problems.append("findings without `destination` ("
                                + ", ".join(no_dest) + "): say where the owner "
                                "sent each one (a queue item, or accepted)")
            if unsigned:
                problems.append("no owner-signed decision for: "
                                + ", ".join(unsigned))
            if problems:
                l4_block("l4_waived_unbacked",
                         "`status: waived` but:\n    - " + "\n    - ".join(problems)
                         + "\n  A decision is a waiver in `.claude/waivers/` with "
                         "`motivo: achado-decidido`, `escopo: <finding id>`, every "
                         "required field (autor, criado_em, revisit_trigger, ...), no "
                         "`status: proposta`/`recusada` and an unexpired date. The "
                         "agent never signs one; write `status: findings` and "
                         "`verdict: needs-human` (propose with `waivers.propose` in "
                         "an autonomous run).")

    # An unknown `proof_level`. Under ANY verdict, like the level names.
    unknown_level = unknown_proof_level(content, fallback)
    if unknown_level is not None:
        print(
            f"[build-hex proof-verdict-guard] BLOCKED: {file_path} declares "
            f"proof_level: \"{cut_line(unknown_level)}\" "
            f"(verdict: {cut_line(declared)}), "
            f"which is not one of the accepted values: "
            f"{', '.join(f'`{v}`' for v in PROOF_LEVELS)}.\n"
            f"  Drop the field or write `proof_level: full` when the full proof "
            f"ran; write `none` only when `cepa queue proof-level <item>` "
            f"answers it.",
            file=sys.stderr,
        )
        emit_verdict(verdict=declared, blocked="unknown_proof_level")
        sys.exit(2)

    refusal = None if ui else reasons_refusal(content, declared, parse_error)
    if refusal:
        tag, body = refusal
        print(f"[build-hex proof-verdict-guard] BLOCKED: {file_path} {body}",
              file=sys.stderr)
        # An odd verdict (`unproven.`, a list) is logged as `unproven`.
        emit_verdict(verdict=declared
                     if tag in ("unreadable_proof", "reasons_on_proven")
                     else "unproven", blocked=tag)
        sys.exit(2)

    # The mutation result has to match. Under ANY verdict, like the level names.
    mismatch = result_problem(content, fallback, file_path, hook_cwd)
    if mismatch:
        tag, body = mismatch
        print(f"[build-hex proof-verdict-guard] BLOCKED: {file_path} {body}",
              file=sys.stderr)
        emit_verdict(verdict=declared, blocked=tag)
        sys.exit(2)

    if not isinstance(verdict, str) or verdict.strip().lower() != "proven":
        extra = {}
        # exactly the verdict `cepa metrics` counts (CS-9). `reasons_refusal`
        # has checked the list, read by PyYAML; it never checks a `ui-*` file.
        if declared == "unproven" and not ui:
            import yaml
            extra["reasons"] = yaml.safe_load(content)["unproven_reasons"]
        emit_verdict(verdict=declared, **extra)
        sys.exit(0)  # only `proven` can be contradicted

    try:
        problem = proof_level_problem(content, fallback, file_path, hook_cwd)
    except Exception as exc:  # an exit 1 would not block: refuse
        problem = one_line(f"internal error in the check "
                           f"({type(exc).__name__}: {exc})")
    if problem:
        print(
            f"[build-hex proof-verdict-guard] BLOCKED: {file_path} declares "
            f"verdict: proven with proof_level: none, but {problem}.\n"
            f"  `none` waives the proof only for a diff made entirely of plain "
            f"markdown. Run `cepa queue proof-level <item>`; unless it answers "
            f"`none`, run the full proof and write the file without "
            f"`proof_level: none`.",
            file=sys.stderr,
        )
        emit_verdict(verdict="proven", blocked="proof_level_none_unbacked")
        sys.exit(2)

    if waiver:
        print(
            f"[build-hex proof-verdict-guard] BLOCKED: {file_path} declares "
            f"verdict: proven ao lado de uma dispensa (waiver_proposto / "
            f"dispensa_proposta / waiver / dispensa).\n"
            f"  Uma dispensa proposta é uma pergunta ao dono, não prova; "
            f"veredito computado: needs-human.\n"
            f"  Grave `verdict: needs-human` e deixe o `waiver_proposto` "
            f"apontando para o arquivo em `.claude/waivers/`. Só o "
            f"`cepa queue answer` do dono converte a proposta em dispensa.",
            file=sys.stderr,
        )
        emit_verdict(verdict="proven", blocked="waiver_proposto")
        sys.exit(2)

    if fallback and any(v == "waived" for _, v in statuses):
        print(
            f"[build-hex proof-verdict-guard] BLOCKED: {file_path} declares "
            f"verdict: proven with `waived`, but the artifact could not be read "
            f"as YAML, so the waiver could not be verified.\n"
            f"  Fix the YAML so the guard can check `.claude/waivers/`, or write "
            f"`verdict: needs-human`.",
            file=sys.stderr,
        )
        emit_verdict(verdict="proven", blocked="l2_waived_unverifiable")
        sys.exit(2)

    if facts and facts[1] == "perturbation" and facts[0] == "pass" \
            and (not facts[3] or facts[2]):
        why = ("l3_load_bearing.perturbation.status is not `pass`" if not facts[3]
               else "`uncovered_lines` is not empty: " + ", ".join(facts[2]))
        print(
            f"[build-hex proof-verdict-guard] BLOCKED: {file_path} declares "
            f"verdict: proven with `l2_coverage` `technique: perturbation`, but "
            f"{why}.\n"
            f"  Coverage by perturbation holds only when every changed behavior "
            f"hunk was broken on purpose and went red. Write `status: assumed` "
            f"(or `gap`) listing the unbroken hunks in `uncovered_lines`, and "
            f"verdict needs-human.",
            file=sys.stderr,
        )
        emit_verdict(verdict="proven", blocked="l2_perturbation_unbacked")
        sys.exit(2)

    unknown = unknown_statuses(statuses)
    if unknown:
        lines = "".join(
            f"    - {p}.status: {v!r} — legítimos: {', '.join(allowed)}\n"
            for p, v, allowed in unknown)
        print(
            f"[build-hex proof-verdict-guard] BLOCKED: {file_path} declares "
            f"verdict: proven with a status outside the level's closed enum:\n{lines}"
            f"  O portão compara contra o enum FECHADO de cada nível, não contra\n"
            f"  uma lista de proibidos — valor desconhecido bloqueia. Foi assim que\n"
            f"  WEGO-1779 e 1793 chegaram a `proven` com um `n/a` que o esquema do L4\n"
            f"  não oferecia, enquanto o 1962 codificou o MESMO cenário como\n"
            f"  `skipped` e foi para NEEDS-HUMAN. Um typo não pode virar aprovação.\n"
            f"  Escolha um valor do enum ou devolva NEEDS-HUMAN dizendo o que falta.",
            file=sys.stderr,
        )
        emit_verdict(verdict="proven", blocked="unknown_status")
        sys.exit(2)

    if na_violations:
        lines = "".join(f"    - {v}\n" for v in na_violations)
        print(
            f"[build-hex proof-verdict-guard] BLOCKED: {file_path} declares "
            f"verdict: proven with `l4_adversarial_input.status: n/a`, but the "
            f"n/a doesn't hold up:\n{lines}"
            f"  `n/a` no L4 significa \"este diff não abre superfície de entrada\"\n"
            f"  — é uma afirmação sobre o diff, não uma dispensa. Ela exige um\n"
            f"  `reason:` escrito e um diff que não a contradiga.\n"
            f"  Se a superfície existe, rode a checagem e declare clean/findings.\n"
            f"  Se não consegue rodar, `skipped` → NEEDS-HUMAN é a saída honesta.",
            file=sys.stderr,
        )
        emit_verdict(verdict="proven", blocked="l4_na_unjustified")
        sys.exit(2)

    if doubles:
        undeclared = [c for c, d in doubles if d is None]
        substituted = [(c, d) for c, d in doubles if d is not None]
        lines = "".join(f"    - {c}  ← substituído por {d}\n" for c, d in substituted)
        lines += "".join(f"    - {c}  ← `substituted_by_double` não declarado\n"
                         for c in undeclared)
        print(
            f"[build-hex proof-verdict-guard] BLOCKED: {file_path} declares "
            f"verdict: proven, but the covering test does not exercise the changed "
            f"code:\n{lines}"
            f"  Um dublê no lugar da classe que o card corrigiu faz o teste medir o\n"
            f"  DUBLÊ, não a correção — quebrar produção de propósito deixa o teste\n"
            f"  verde. Foi o padrao dominante em quatro cards (1726, 1770, 1779, 1783).\n"
            f"  Dublê na fronteira do fornecedor (WireMock no lugar da PlugSign) é\n"
            f"  correto; dublê no lugar do adapter alterado invalida a prova.\n"
            f"  Rode o teste de aceite com o adapter REAL (mock.enabled=false) e o\n"
            f"  WireMock no lugar do fornecedor, perturbe a classe alterada e exija\n"
            f"  VERMELHO. Depois declare `substituted_by_double: none` em cada classe.\n"
            f"  Um campo ausente é bloqueio igual: silêncio nao e resposta.",
            file=sys.stderr,
        )
        emit_verdict(verdict="proven", blocked="double_substitution")
        sys.exit(2)

    forbidding = sorted({v for _, v in statuses if v in FORBIDDING_STATUSES})
    if not forbidding:
        try:
            untreated_mutants = mutants_problem(content, fallback, file_path,
                                                hook_cwd)
        except Exception as exc:  # an exit 1 would not block: refuse
            untreated_mutants = ("mutants_unreadable", one_line(
                f"could not be checked against the mechanical mutation "
                f"({type(exc).__name__}: {exc})"))
        if untreated_mutants:
            tag, body = untreated_mutants
            print(f"[build-hex proof-verdict-guard] BLOCKED: {file_path} {body}",
                  file=sys.stderr)
            emit_verdict(verdict="proven", blocked=tag)
            sys.exit(2)
        emit_verdict(verdict="proven")
        sys.exit(0)  # proven is consistent with the levels

    computed = "unproven" if any(s in UNPROVEN_STATUSES for s in forbidding) else "needs-human"
    print(
        f"[build-hex proof-verdict-guard] BLOCKED: {file_path} declares "
        f"verdict: proven, but these level statuses forbid it: "
        f"{', '.join(forbidding)}.\n"
        f"  Per the Verdict routing in proof-reviewer.md, `proven` is "
        f"structurally unavailable when any level is "
        f"skipped/assumed/survived/gap or L4 has findings — a skipped or "
        f"assumed check is the human's to waive, never yours.\n"
        f"  Computed verdict: {computed}. Rewrite the artifact with "
        f"`verdict: {computed}` and report THAT verdict to the orchestrator.\n"
        f"  Do NOT edit this hook or any enforcement file to bypass this. If "
        f"you believe the block is wrong, return NEEDS-HUMAN and say so.",
        file=sys.stderr,
    )
    _t_emit("proof_block", cwd=hook_cwd, card=card,
            declared="proven", computed=computed,
            refused_file=keep_refused(card, content))
    sys.exit(2)


if __name__ == "__main__":
    main()
