#!/usr/bin/env python3
"""`cepa queue ready` and `cepa queue status` count the same and say it once.

Defect (queue item telas-da-fila-contam-igual): `ready` did not show blocks, and
`status` said "1 de 34 prontos" while a run would take all 34, because it
subtracted the items with no Epic. Three screens counted three ways.

Contract, against the real CLI in a temp git repo:

  - ONE count: `ready` and `status` both ask build_batch with the same
    reservation rule (root-aware), so an item reserved from another host whose
    run heartbeat is stale is counted by both, and one whose heartbeat is alive
    by neither;
  - `status` headline is one line: "N de M pendentes prontos", then
    ", K deles sem Epic" when K>0, then ", J com pendência descoberta: a (n)",
    then "; os outros esperam você ou outro item" when N<M. No list of ids, no
    separate "à parte" lines;
  - no repeated warnings: a ready item prints ONE line ("pronto: o próximo cepa
    run pega", plus " (sem Epic)"); an item with an open discovered pending
    point never prints "pronto:", it prints "pegável: ... mesmo com pendência
    aberta" (owner, fb-20261110-1);
  - `status --json`: `prontos` = the `ready` number; `pronto` true for a ready
    no-Epic item, false with an open pending point; `ready --json` entries carry
    `block`, and a queue with declared blocks carries `blocos`;
  - `ready` text groups the items under the block headers of `status`, EVERY
    declared block shows (empty ones with " · nada pronto" / " · concluído"),
    "sem bloco" last; a queue without blocks prints as before;
  - the messages `status` prints say `cepa run ...` / `cepa queue ...`.

Run with `python3 tests/test_queue_screens_count_alike.py`.
"""
import json
import re
import socket
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

try:
    import yaml
except ImportError:
    print("✗ precisa de PyYAML (pip install pyyaml)", file=sys.stderr)
    sys.exit(2)

REPO = Path(__file__).resolve().parent.parent
CEPA_QUEUE = REPO / "common" / "bin" / "cepa-queue"
FAILURES = []
PHRASE = "ainda não priorizado: entrou no fim da fila"


def check(name, cond, detail=""):
    print(f"  ok  {name}" if cond else f"FAIL  {name}  {str(detail)[:500]}")
    if not cond:
        FAILURES.append(name)


def run(repo, *args):
    return subprocess.run([sys.executable, str(CEPA_QUEUE)] + list(args),
                          capture_output=True, text=True, cwd=str(repo))


def item(ident, status="pending", block=None, **extra):
    it = {"id": ident, "title": f"item {ident}", "why": "porque",
          "status": status, "blocked_by": [], "human_pending": None,
          "evidence": None}
    if block is not None:
        it["block"] = block
    it.update(extra)
    return it


def write_queue(root, name, items, blocks=None):
    d = root / ".claude" / "queues" / name
    d.mkdir(parents=True)
    plan = {"schema_version": 2, "mode": "single-track", "queue": name,
            "source": "teste", "items": items}
    if blocks:
        plan["blocks"] = blocks
    (d / "queue.yaml").write_text(yaml.safe_dump(plan, allow_unicode=True),
                                  encoding="utf-8")
    return d / "queue.yaml"


def git_repo(tmp, name="repo"):
    root = Path(tmp) / name
    root.mkdir()
    subprocess.run(["git", "init", "-q", "."], cwd=root, check=True)
    return root


BLOCKS = [{"id": "A", "name": "primeiro", "objective": "fazer o A"},
          {"id": "B", "name": "segundo", "objective": "fazer o B"},
          {"id": "C", "name": "terceiro", "objective": "fazer o C"}]


def blocks_fixture(root):
    """A has ready items, B is open with nothing ready, C is all done; loose
    items sit between and around the A items so the grouping matters."""
    write_queue(root, "alfa", [
        item("L-1"),                                          # 1 loose, ready
        item("A-1", block="A", sem_epic=True),                # 2 ready, no Epic
        item("L-2", why=PHRASE),                              # 3 loose, ready, no Epic (phrase)
        item("A-2", block="A"),                               # 4 ready
        item("A-3", block="A", pendencias=[{"texto": "validar no real"}]),  # 5 open point
        item("B-1", block="B", human_pending="aprove o PR"),  # 6 waits on the owner
        item("B-2", block="B", blocked_by=["B-1"]),           # 7 waits on B-1
        item("C-1", status="done", block="C"),                # 8
        item("C-2", status="done", block="C"),                # 9
    ], blocks=BLOCKS)


def headline(out):
    return next((ln.strip() for ln in out.splitlines()
                 if "pendentes prontos" in ln and "fila" not in ln), "")


def stale_reservation(root, name, heartbeat_age_sec):
    """`name`: R-1 `in_progress`, claimed from ANOTHER host, plus the run state
    file of that host/worktree with a heartbeat `heartbeat_age_sec` old; R-2 is
    plain pending."""
    q = write_queue(root, name, [item("R-1"), item("R-2")])
    plan = yaml.safe_load(q.read_text())
    plan["items"][0]["status"] = "in_progress"
    plan["items"][0]["claimed_by"] = {
        "session_id": "s-velha", "pid": 4242,
        "hostname": "outra-maquina.exemplo", "cwd": f"/noite/{name}",
        "branch": "until/x",
        "started_at": datetime.now().astimezone().isoformat()}
    q.write_text(yaml.safe_dump(plan, allow_unicode=True), encoding="utf-8")
    until = q.parent / "until"
    until.mkdir()
    beat = datetime.now().astimezone() - timedelta(seconds=heartbeat_age_sec)
    (until / "r.estado.json").write_text(json.dumps({
        "run": "r", "estado": "rodando", "host": "outra-maquina.exemplo",
        "arvore": f"/noite/{name}",
        "heartbeat": beat.isoformat(timespec="seconds")}), encoding="utf-8")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = git_repo(tmp)
        blocks_fixture(root)
        assert socket.gethostname()

        # ── one count ────────────────────────────────────────────────────
        rj = json.loads(run(root, "ready", "--json").stdout)
        fila = rj["filas"][0]
        ready_ids = [p["id"] for p in fila["prontos"]]
        check("ready: a run would take the five pending with no hold",
              ready_ids == ["L-1", "A-1", "L-2", "A-2", "A-3"], ready_ids)
        sj = json.loads(run(root, "status", "alfa", "--json").stdout)
        check("status --json prontos == ready's number",
              sj["prontos"] == len(ready_ids), (sj["prontos"], ready_ids))
        by = {i["id"]: i for i in sj["items"]}
        check("no-Epic ready item is `pronto` true (flag and phrase)",
              by["A-1"]["pronto"] is True and by["L-2"]["pronto"] is True
              and by["A-1"]["sem_epic"] is True and by["L-2"]["sem_epic"] is True,
              str({k: by[k]["pronto"] for k in ("A-1", "L-2")}))
        check("open pending point: `pronto` false, `pegavel` true",
              by["A-3"]["pronto"] is False and by["A-3"]["pegavel"] is True,
              str(by["A-3"]))
        check("plain ready item stays `pronto` true",
              by["A-2"]["pronto"] is True and by["L-1"]["pronto"] is True)

        # ── status text: one headline, no "à parte" lines ────────────────
        st = run(root, "status", "alfa")
        out = st.stdout
        check("status headline says N de M, sem Epic, pendência, esperam",
              headline(out) == "5 de 7 pendentes prontos, 2 deles sem Epic, "
              "1 com pendência descoberta: A-3 (1); os outros esperam você ou "
              "outro item", repr(headline(out)))
        check("headline lists no ready ids", "para o agente:" not in out, out)
        check("no separate 'à parte' lines",
              "à parte" not in out, out)
        check("sem Epic line is not repeated per item",
              "entrou por cepa queue add" not in out and "sem Epic: entrou" not in out,
              out)
        check("ready no-Epic item prints one line with (sem Epic)",
              out.count("pronto: o próximo cepa run pega (sem Epic)") == 2
              and "pegável: não conta" not in out, out)
        check("plain ready item prints the plain line",
              out.count("pronto: o próximo cepa run pega\n") == 2, out)
        olines = out.splitlines()
        at = next(i for i, ln in enumerate(olines) if "A-3 —" in ln)
        a3 = "\n".join(ln for ln in olines[at + 1:at + 6]
                       if ln.startswith(" " * 7))
        check("open point: no 'pronto:', one 'pegável' line, point listed",
              "pronto: o próximo" not in a3
              and "pegável: o próximo cepa run pega mesmo com pendência aberta" in a3
              and "pendência descoberta 1: validar no real" in a3, a3)
        check("status text names `cepa run` / `cepa queue`, never the old names",
              "cepa-until" not in out and "cepa-run" not in out
              and "cepa-queue" not in out, out)

        # ── item detail keeps the full "sem Epic" section ────────────────
        det = run(root, "status", "alfa", "A-1").stdout
        check("detail: status line says pronto, sem Epic section stays",
              "pending (pendentes) · pronto: o próximo cepa run pega" in det
              and "sem Epic:\n  entrou por cepa queue add" in det
              and "cepa-until" not in det and "cepa-queue" not in det, det)

        # ── ready --json: block and blocos ───────────────────────────────
        pb = {p["id"]: p.get("block", "AUSENTE") for p in fila["prontos"]}
        check("ready --json entries carry `block` (null when none)",
              pb == {"L-1": None, "A-1": "A", "L-2": None, "A-2": "A",
                     "A-3": "A"}, pb)
        check("ready --json: queue with blocks carries `blocos` like status",
              fila.get("blocos") == sj["blocos"] and len(sj["blocos"]) == 3,
              str(fila.get("blocos")))

        # ── ready text: grouped by block ─────────────────────────────────
        rt = run(root, "ready").stdout
        lines = rt.splitlines()
        want = ["A · primeiro · 0/3", "B · segundo · 0/2 · nada pronto",
                "C · terceiro · 2/2 · concluído", "sem bloco"]
        idx = [lines.index(w) if w in lines else -1 for w in want]
        check("ready text: every declared block shows, 'sem bloco' last",
              all(i >= 0 for i in idx) and idx == sorted(idx), rt)
        check("ready text: header is the same N de M as status",
              "fila alfa · 5 de 7 pendentes prontos" in rt, rt)
        if all(i >= 0 for i in idx):
            a_part = lines[idx[0]:idx[1]]
            loose = lines[idx[3]:]
            check("ready text: A items grouped with queue position",
                  [l.strip() for l in a_part[1:]] ==
                  ["2. A-1 — item A-1", "4. A-2 — item A-2",
                   "5. A-3 — item A-3"], a_part)
            check("ready text: loose items under 'sem bloco' with position",
                  [l.strip() for l in loose[1:] if l.strip()] ==
                  ["1. L-1 — item L-1", "3. L-2 — item L-2"], loose)
        check("ready text: no pt-BR regression, no old command names",
              "cepa-until" not in rt and "cepa-run" not in rt, rt)

        # ── queue without blocks: ready unchanged ────────────────────────
        root2 = git_repo(tmp, "plain")
        write_queue(root2, "beta", [item("P-1"), item("P-2", blocked_by=["P-1"]),
                                    item("P-3", human_pending="decida")])
        rt2 = run(root2, "ready").stdout
        check("no blocks: ready text has no block header and keeps the lines",
              "fila beta · 2 de 3 pendentes prontos" in rt2
              and "sem bloco" not in rt2 and "  1. P-1 — item P-1" in rt2
              and "espera: P-1 (entra antes neste lote)" in rt2, rt2)
        rj2 = json.loads(run(root2, "ready", "--json").stdout)["filas"][0]
        check("no blocks: json has `block` null and no `blocos`",
              all(p.get("block", "AUSENTE") is None for p in rj2["prontos"])
              and not rj2.get("blocos"), str(rj2))
        sh = run(root2, "status", "beta").stdout
        check("no blocks: status headline, no 'deles sem Epic'",
              headline(sh) == "2 de 3 pendentes prontos; os outros esperam "
              "você ou outro item", repr(headline(sh)))

        # ── the reservation rule is the same on both screens ─────────────
        root3 = git_repo(tmp, "reservas")
        stale_reservation(root3, "velha", 3600)
        stale_reservation(root3, "viva", 5)
        for q, want_n, want_m in (("velha", 2, 2), ("viva", 1, 1)):
            f = next(x for x in json.loads(run(root3, "ready", "--json").stdout)["filas"]
                     if x["queue"] == q)
            s = json.loads(run(root3, "status", q, "--json").stdout)
            txt = headline(run(root3, "status", q).stdout)
            check(f"{q}: ready and status --json count the same",
                  len(f["prontos"]) == s["prontos"] == want_n,
                  (len(f["prontos"]), s["prontos"], want_n))
            check(f"{q}: ready's pendentes is status's M",
                  f["pendentes"] == want_m
                  and txt.startswith(f"{want_n} de {want_m} pendentes prontos"),
                  (f["pendentes"], txt))
        rt3 = run(root3, "ready").stdout
        check("ready text agrees: velha 2 de 2, viva 1 de 1",
              "fila velha · 2 de 2 pendentes prontos" in rt3
              and "fila viva · 1 de 1 pendentes prontos" in rt3, rt3)

        # ── mutants the proof found open ─────────────────────────────────
        root4 = git_repo(tmp, "extra")
        write_queue(root4, "xis", [
            item("X-1", status="done", block="D", anotacoes=[
                {"em": "2026-12-01T10:00:00", "autor": "t", "texto": "corrigido"}]),
            item("X-2", block="Z"),                                   # block not declared
            item("X-3", sem_epic=True, pendencias=[{"texto": "conferir"}]),
        ], blocks=[{"id": "D", "name": "feito", "objective": "o D"},
                   {"id": "E", "name": "vazio", "objective": "o E"}])
        xs = run(root4, "status", "xis").stdout
        check("no-Epic item with an open point: one plain 'pegável' line with (sem Epic)",
              "pegável: o próximo cepa run pega mesmo com pendência aberta (sem Epic)\n"
              in xs, xs)
        check("annotated item points at `cepa queue show`, never `cepa-queue show`",
              "cepa queue show xis X-1" in xs and "cepa-queue show" not in xs, xs)
        xr = run(root4, "ready").stdout
        xl = xr.splitlines()
        check("ready item of an undeclared block is listed under 'sem bloco'",
              "sem bloco" in xl and any("X-2 — item X-2" in ln
                                        for ln in xl[xl.index("sem bloco"):]), xr)
        check("declared block with zero items says 'nada pronto', not 'concluído'",
              "E · vazio · 0/0 · nada pronto" in xl
              and "concluído" not in "\n".join(l for l in xl if l.startswith("E ")), xr)
        scr = subprocess.run(
            [sys.executable, str(CEPA_QUEUE), "status", "alfa"], capture_output=True,
            text=True, cwd=str(root),
            env={"PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
                 "HOME": str(root), "CEPA_COLOR": "sempre", "COLUMNS": "200"}).stdout
        check("terminal: 'pronto' label is green, 'pegável' label is yellow",
              re.search(r"\x1b\[(?:[0-9;]*;)?32m↳ pronto: ", scr) is not None
              and re.search(r"\x1b\[(?:[0-9;]*;)?33m↳ pegável: ", scr) is not None,
              repr(scr[scr.find("pronto") - 40:scr.find("pronto") + 40]))

    print()
    if FAILURES:
        print(f"{len(FAILURES)} falha(s)")
        return 1
    print("tudo certo")
    return 0


if __name__ == "__main__":
    sys.exit(main())
