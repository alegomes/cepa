#!/usr/bin/env python3
"""L4 adversarial findings the owner already decided can let the proof close.

Origin (BACKLOG.md § "A prova não tem como registrar achado adversarial que o
dono já aceitou ou encaminhou", fb-20261212-1): `l4_adversarial_input` offered
only clean | findings | skipped | n/a, and `findings` meant NEEDS-HUMAN forever,
even after the owner decided the destination of every finding (CLI-WEGO: 8
findings, 5 sent to the queue, 3 accepted). Construction mode never closed.

The rule, mirroring the L2 waiver:
  - `l4_adversarial_input.status: waived` is valid only when EVERY finding is a
    mapping with an `id` and a `destination`, and each `id` has a valid,
    unexpired, owner-signed `achado-decidido` waiver in `.claude/waivers/`
    (escopo = the finding id). The agent never signs; it only cites.
  - `status: findings` when every finding already has its signed decision is
    blocked under ANY verdict: the owner already answered, do not ask again.
"""
import json
import os
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

from _isolated_telemetry import isolate

isolate()
TELE = Path(tempfile.mkdtemp(prefix="proof-l4-tele-")).resolve()
os.environ["CEPA_TELEMETRY_DIR"] = str(TELE)

REPO = Path(__file__).resolve().parent.parent
HOOK = Path(os.environ.get("CEPA_PROOF_GUARD_HOOK")
            or REPO / "build-hex" / "hooks" / "proof-verdict-guard.py")
FAILURES = []
TMP = Path(tempfile.mkdtemp(prefix="proof-l4-")).resolve()
PAST = (date.today() - timedelta(days=30)).isoformat()

IDS = [f"CLI-WEGO/f{i}" for i in range(1, 9)]
DESTS = ["fila: corrigir-f1", "fila: corrigir-f2", "fila: corrigir-f3",
         "fila: corrigir-f4", "fila: corrigir-f5", "aceito", "aceito", "aceito"]


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def make_repo(name):
    root = TMP / name
    (root / "docs" / "proof").mkdir(parents=True)
    (root / ".claude" / "waivers").mkdir(parents=True)
    return root


def sign(root, scope, motivo="achado-decidido", status=None, trigger=None):
    import yaml
    d = {"motivo": motivo, "escopo": scope, "razao": "dono decidiu o destino",
         "autor": "alegomes", "criado_em": "2026-12-12",
         "revisit_trigger": trigger or "quando o achado for corrigido"}
    if status:
        d["status"] = status
    path = Path(root) / ".claude" / "waivers" / f"{motivo}--{scope.replace('/', '-').lower()}.yaml"
    path.write_text(yaml.safe_dump(d, allow_unicode=True, sort_keys=False))
    return path


def l4_yaml(status, findings):
    s = f"  l4_adversarial_input:\n    status: {status}\n"
    if findings is None:
        return s
    s += "    findings:\n" if findings else "    findings: []\n"
    for f in findings:
        if isinstance(f, str):
            s += f'      - "{f}"\n'
            continue
        s += f'      - id: "{f["id"]}"\n        summary: "entrada hostil"\n'
        if f.get("destination"):
            s += f'        destination: "{f["destination"]}"\n'
    return s


def artifact(verdict, status, findings):
    return ("schema_version: 2\ncard: CLI-WEGO\n"
            f"verdict: {verdict}\n"
            "scope:\n  changed_classes:\n    - class: \"common/bin/x\"\n      module: bin\n"
            "      external_observable: false\n      substituted_by_double: none\n"
            "levels:\n  l3_load_bearing:\n    pit:\n      status: absent\n"
            "    perturbation:\n      status: pass\n"
            "  l2_coverage:\n    status: pass\n    technique: perturbation\n"
            '    uncovered_lines: []\n    run: "3 perturbations went red"\n'
            + l4_yaml(status, findings))


def all_findings(n=8):
    return [{"id": IDS[i], "destination": DESTS[i]} for i in range(n)]


def run(root, content):
    fp = str(Path(root) / "docs" / "proof" / "CLI-WEGO.yaml")
    payload = json.dumps({"tool_name": "Write",
                          "tool_input": {"file_path": fp, "content": content},
                          "cwd": str(root)})
    return subprocess.run([sys.executable, str(HOOK)], input=payload,
                          capture_output=True, text=True, cwd=str(root),
                          env=dict(os.environ, CEPA_TELEMETRY_DIR=str(TELE)))


# 1. eight findings, eight signed decisions → proven passes
r8 = make_repo("eight")
for i in IDS:
    sign(r8, i)
r = run(r8, artifact("proven", "waived", all_findings()))
check("8 findings + 8 signed decisions: proven is accepted", r.returncode == 0, r.stderr)

# 2. seven signed of eight → blocked, naming the one missing
r7 = make_repo("seven")
for i in IDS[:7]:
    sign(r7, i)
r = run(r7, artifact("proven", "waived", all_findings()))
check("8 findings + 7 signed: proven is refused", r.returncode == 2, r.stderr)
check("the refusal names the finding without a decision", IDS[7] in r.stderr, r.stderr)

# 3. a proposal is not a signature
rp = make_repo("proposal")
for i in IDS[:7]:
    sign(rp, i)
sign(rp, IDS[7], status="proposta")
r = run(rp, artifact("proven", "waived", all_findings()))
check("a proposed decision (status: proposta) does not count", r.returncode == 2, r.stderr)

# 4. an expired decision does not count
rx = make_repo("expired")
for i in IDS[:7]:
    sign(rx, i)
sign(rx, IDS[7], trigger=f"revisar em {PAST}")
r = run(rx, artifact("proven", "waived", all_findings()))
check("an expired decision does not count", r.returncode == 2, r.stderr)

# 5. a waiver with another reason (the L2 one) does not count
rm = make_repo("other-motivo")
for i in IDS[:7]:
    sign(rm, i)
sign(rm, IDS[7], motivo="nada-a-provar")
r = run(rm, artifact("proven", "waived", all_findings()))
check("a `nada-a-provar` waiver does not sign an L4 finding", r.returncode == 2, r.stderr)

# 6. a finding without a destination is refused, even if signed
rd = make_repo("no-dest")
for i in IDS:
    sign(rd, i)
fs = all_findings()
fs[2] = {"id": IDS[2]}
r = run(rd, artifact("proven", "waived", fs))
check("a finding without `destination` is refused", r.returncode == 2, r.stderr)
check("the refusal names the finding without destination", IDS[2] in r.stderr, r.stderr)

# 7. a finding written as a bare string has no id to match
rs = make_repo("bare-string")
for i in IDS:
    sign(rs, i)
fs = all_findings()
fs[0] = "SQL injection no campo nome"
r = run(rs, artifact("proven", "waived", fs))
check("a finding without `id` is refused", r.returncode == 2, r.stderr)

# 8. waived with no findings: nothing to waive
re_ = make_repo("empty")
r = run(re_, artifact("proven", "waived", []))
check("`waived` with no findings is refused", r.returncode == 2, r.stderr)

# 9. `findings` when every finding is already decided → steer to waived
rf = make_repo("findings-decided")
for i in IDS:
    sign(rf, i)
r = run(rf, artifact("needs-human", "findings", all_findings()))
check("`findings` with every decision signed is refused (do not ask again)",
      r.returncode == 2, r.stderr)
check("the refusal says to write `status: waived`", "waived" in r.stderr, r.stderr)

# 10. `findings` with a decision still missing stays a legitimate needs-human
r = run(r7, artifact("needs-human", "findings", all_findings()))
check("`findings` with one decision missing + needs-human is allowed",
      r.returncode == 0, r.stderr)

# 11. needs-human with an unbacked `waived` is still refused (any verdict)
r = run(r7, artifact("needs-human", "waived", all_findings()))
check("`waived` unbacked is refused under needs-human too", r.returncode == 2, r.stderr)

# 12. unparseable artifact with `waived` under proven: cannot verify, blocked
ru = make_repo("unparseable")
bad = artifact("proven", "waived", all_findings()) + "  : : [unclosed\n"
r = run(ru, bad)
check("unparseable `waived` + proven is refused", r.returncode == 2, r.stderr)

# 13. the decision is also found in the main clone of a linked worktree
main = make_repo("main-clone")
subprocess.run(["git", "init", "-q", str(main)], check=True)
subprocess.run(["git", "-C", str(main), "-c", "user.email=t@t", "-c", "user.name=t",
                "commit", "-q", "--allow-empty", "-m", "init"], check=True)
wt = TMP / "linked-wt"
subprocess.run(["git", "-C", str(main), "worktree", "add", "-q", "--detach", str(wt)],
               check=True)
(wt / "docs" / "proof").mkdir(parents=True)
for i in IDS:
    sign(main, i)
r = run(wt, artifact("proven", "waived", all_findings()))
check("decisions signed in the main clone count inside a linked worktree",
      r.returncode == 0, r.stderr)

# 14. two findings with the same id would share one signature
rdup = make_repo("dup-id")
for i in IDS:
    sign(rdup, i)
fs = all_findings()
fs[7] = {"id": IDS[0], "destination": "aceito"}
r = run(rdup, artifact("proven", "waived", fs))
check("two findings with the same `id` are refused", r.returncode == 2, r.stderr)
check("the refusal names the repeated id", IDS[0] in r.stderr and "repeated" in r.stderr,
      r.stderr)

# 15. `findings` with a repeated id is not steered to `waived` (it would be refused)
r = run(rdup, artifact("needs-human", "findings", fs))
check("`findings` with a repeated id + needs-human is allowed (no steering to waived)",
      r.returncode == 0, r.stderr)

# 16. a refused decision (status: recusada) does not count
rr = make_repo("refused")
for i in IDS[:7]:
    sign(rr, i)
sign(rr, IDS[7], status="recusada")
r = run(rr, artifact("proven", "waived", all_findings()))
check("a refused decision (status: recusada) does not count", r.returncode == 2, r.stderr)
check("the refusal names the finding whose decision was refused", IDS[7] in r.stderr,
      r.stderr)

# 17. ids that differ only in case/punctuation match the same signature: refused
rk = make_repo("key-collide")
for i in IDS:
    sign(rk, i)
fs = all_findings()
fs[7] = {"id": "cli wego f1", "destination": "aceito"}
r = run(rk, artifact("proven", "waived", fs))
check("ids that collapse to the same key (CLI-WEGO/f1, cli wego f1) are refused",
      r.returncode == 2, r.stderr)

# 18. `findings` with ids that collapse to one key is not steered to `waived`
r = run(rk, artifact("needs-human", "findings", fs))
check("`findings` with colliding ids + needs-human is allowed (no steering to waived)",
      r.returncode == 0, r.stderr)

print()
if FAILURES:
    print(f"{len(FAILURES)} failure(s): {FAILURES}")
    sys.exit(1)
print("all proof L4 owner-decision tests passed")
