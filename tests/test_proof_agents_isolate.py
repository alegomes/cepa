#!/usr/bin/env python3
"""The agents that break code on purpose run every broken version through
`cepa-isolate` (queue mutacao-nao-mata-processos, item KP-3).

Why it exists: on 2026-12-13 (00:34 and 14:40) the build-hex proof-reviewer
broke a shell script on purpose in its throwaway worktree and ran it; both
broken versions ended up running `kill -- -1`, and every open Claude session
of the user died (fb-20261213-1, fb-20261213-2). The worktree isolated the
files, not the processes. KP-1 built the wrapper (`common/bin/cepa-isolate`);
this test pins that the text of each agent that perturbs code orders it, with
the literal command.

Checked here:
  1. every agent file of the repo whose `Writes` row allows "transient source
     perturbations" is found (proof-reviewer and ui-proof-reviewer at least), and none of
     them lacks the rule — a third perturbing agent added later fails here
     until it carries the rule too;
  2. each one carries a safety rule naming the literal `cepa-isolate -- `
     prefix, the incident (fb-20261213) and what to do when the wrapper
     refuses (never run unprotected: the level is `skipped` -> NEEDS-HUMAN);
  3. proof-reviewer: every `./mvnw` line of its fenced command blocks starts
     with `cd /tmp/proof-<KEY> && cepa-isolate -- `, so a copied command is
     already wrapped and passes the lock; the Bug section's red-at-base run
     names the wrapper too;
  4. ui-proof-reviewer: the perturbed instance's `build:` and `serve:` run
     through the wrapper as `sh -c '<field>'` (they are shell strings), and
     the text says the browser stays outside and why (Chromium's own sandbox
     cannot start inside sandbox-exec);
  5. every concrete example of the rule is written as
     `cd /tmp/<tree> && cepa-isolate -- ...` and the build-hex bash-path-lock
     lets it through for the proof-reviewer (from the project root the same
     command is denied, so an example without the `cd` would cost a denial).

No dependencies — run with `python3 tests/test_proof_agents_isolate.py`.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PROOF = "build-hex/agents/proof-reviewer.md"
UI_PROOF = "common/agents/ui-proof-reviewer.md"
PREFIX = "cepa-isolate -- "

FAILS = []


def check(label, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + label)
    if not ok:
        FAILS.append(label)
        if detail:
            print("     " + detail.replace("\n", "\n     "))


def read(rel):
    return (REPO / rel).read_text(encoding="utf-8")


def perturbing_agents():
    """Agent files that tell the agent to perturb source in a throwaway tree."""
    found = []
    for path in sorted(REPO.glob("*/agents/*.md")):
        txt = path.read_text(encoding="utf-8")
        # The marker is the agent's own `Writes` row: an agent allowed to
        # write "transient source perturbations" breaks code on purpose. The
        # qa-engineers also say "perturb" and "throwaway worktree", but only
        # to forbid it, so a plain word match would count them.
        if re.search(r"transient source perturbations", txt, re.I):
            found.append(path.relative_to(REPO).as_posix())
    return found


def safety_rule(txt):
    """The bullet of `## Hard safety rules` that names the wrapper, or ''."""
    m = re.search(r"^## Hard safety rules\n(.*?)(?=^## )", txt, re.S | re.M)
    if not m:
        return ""
    for bullet in re.split(r"\n(?=- )", m.group(1)):
        if "cepa-isolate" in bullet:
            return " ".join(bullet.split())  # the markdown wraps lines
    return ""


def fenced_lines(txt):
    lines = []
    for block in re.findall(r"^```[^\n]*\n(.*?)^```", txt, re.S | re.M):
        lines.extend(block.splitlines())
    return lines


def test_every_perturbing_agent_is_found():
    found = perturbing_agents()
    check("os dois agentes de prova estão entre os que quebram código",
          PROOF in found and UI_PROOF in found, f"achados: {found}")
    for rel in found:
        check(f"{rel} manda rodar a versão quebrada pelo isolador",
              PREFIX in read(rel))


def test_safety_rule_names_command_incident_and_refusal():
    # Every agent that breaks code, not only the two known ones: a third one
    # that mentions the wrapper in passing, without the rule, fails here.
    for rel in sorted(set(perturbing_agents()) | {PROOF, UI_PROOF}):
        rule = safety_rule(read(rel))
        check(f"{rel}: há uma regra de segurança sobre o isolador", bool(rule))
        check(f"{rel}: a regra traz o comando literal `{PREFIX}<comando>`",
              f"`{PREFIX}" in rule, rule[:300])
        check(f"{rel}: a regra cita o incidente fb-20261213",
              "fb-20261213" in rule)
        # The refusal sentence itself, not the whole rule: the rule says
        # `skipped` elsewhere too (ui-proof-reviewer, the sh -c clause).
        m = re.search(r"If `cepa-isolate` refuses.*?NEEDS-HUMAN\.", rule)
        refusal = m.group(0) if m else ""
        check(f"{rel}: a regra proíbe rodar sem proteção quando o isolador recusa",
              re.search(r"never (run|re-run) .*without", refusal, re.I)
              is not None and "skipped" in refusal and "127" in refusal
              and "126" in refusal, refusal or rule[:600])


def test_proof_reviewer_commands_are_wrapped():
    txt = read(PROOF)
    mvnw = [ln.strip() for ln in fenced_lines(txt) if "./mvnw" in ln]
    check("proof-reviewer tem comandos ./mvnw em bloco", bool(mvnw))
    for ln in mvnw:
        check(f"proof-reviewer: bloco entra na cópia e embrulha: {ln[:70]}",
              ln.startswith("cd /tmp/proof-<KEY> && " + PREFIX + "./mvnw"))
    # Anchored on the Bug section itself: the description and the safety
    # rule also say "regression-red-at-base" and "cepa-isolate".
    m = re.search(r"^### Bug cards.*?(?=^## |^### )", txt, re.S | re.M)
    check("proof-reviewer: o vermelho na base também passa pelo isolador",
          m is not None and PREFIX in m.group(0),
          m.group(0)[:400] if m else "seção Bug cards não achada")


def test_ui_proof_reviewer_wraps_build_and_serve():
    txt = read(UI_PROOF)
    m = re.search(r"### 3\. Green→red→green.*?(?=^### |^## )", txt, re.S | re.M)
    section = m.group(0) if m else ""
    check("ui-proof-reviewer: a seção de perturbação existe", bool(section))
    # build:/serve: are shell strings: only `sh -c '<field>'` puts the whole
    # string inside the wrapper (`cepa-isolate -- cd x && node s.js` would
    # isolate the `cd` alone).
    flat = " ".join(section.split())
    check("ui-proof-reviewer: build: da instância quebrada pelo isolador, via sh -c",
          "`cepa-isolate -- sh -c '<build>'`" in flat, section[:400])
    check("ui-proof-reviewer: serve: da instância quebrada pelo isolador, via sh -c",
          "`cepa-isolate -- sh -c '<serve>'`" in flat)
    rule = safety_rule(txt)
    check("ui-proof-reviewer: a regra exige sh -c e diz por quê",
          "cepa-isolate -- sh -c '<build>'" in rule
          and "cepa-isolate -- sh -c '<serve>'" in rule
          and "would isolate only the `cd`" in rule, rule[:600])
    check("ui-proof-reviewer: a regra não traz a forma sem sh -c",
          "cepa-isolate -- <build>" not in rule
          and "cepa-isolate -- <serve>" not in rule)
    check("ui-proof-reviewer: diz que o navegador fica fora e por quê",
          "browser" in rule.lower() and "sandbox initialization failed" in rule,
          rule[:600])


def rule_examples(rule):
    """Backticked spans of the rule that run the wrapper on a concrete command."""
    return [s for s in re.findall(r"`([^`]*cepa-isolate -- [^`]*)`", rule)
            if not re.search(r"cepa-isolate -- <", s)]


def lock(agent, command, cwd):
    payload = {"tool_name": "Bash", "tool_input": {"command": command},
               "agent_type": agent, "cwd": str(cwd)}
    env = dict(os.environ)
    env.pop("CEPA_BASHLOCK_ENFORCE", None)
    p = subprocess.run(
        [sys.executable, str(REPO / "build-hex/hooks/bash-path-lock.py")],
        input=json.dumps(payload), capture_output=True, text=True, env=env,
        timeout=60)
    return p.returncode, p.stderr


def test_rule_examples_pass_the_lock():
    rule = safety_rule(read(PROOF))
    examples = rule_examples(rule)
    check("proof-reviewer: a regra traz exemplos concretos", len(examples) >= 3,
          str(examples))
    proj = Path(tempfile.mkdtemp(prefix="isol-proj-")).resolve()
    subprocess.run(["git", "init", "-q", str(proj)], check=True)
    tree = Path(tempfile.mkdtemp(prefix="proof-isol-")).resolve()
    for ex in examples:
        check(f"exemplo entra na cópia descartável antes: {ex[:60]}",
              ex.startswith("cd /tmp/proof-<KEY> && cepa-isolate -- "))
        cmd = ex.replace("/tmp/proof-<KEY>", str(tree))
        rc, err = lock("build-hex:proof-reviewer", cmd, proj)
        check(f"a trava deixa passar: {ex[:60]}", rc == 0, err[:300])
    bare = ex.split(" && ", 1)[1] if examples else "cepa-isolate -- true"
    rc, _ = lock("build-hex:proof-reviewer", bare, proj)
    check("sem o cd, da raiz, a trava nega (por isso o exemplo traz o cd)",
          rc == 2)
    shutil.rmtree(proj, ignore_errors=True)
    shutil.rmtree(tree, ignore_errors=True)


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
