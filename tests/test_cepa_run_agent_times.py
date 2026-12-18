#!/usr/bin/env python3
"""CS-3 of docs/spec/tempos-do-run.md: the run ledger keeps the time of each agent
that worked on an item. The `item_end` of each attempt carries `agentes` (name,
start, end and seconds of each agent, read from the session transcript Claude
Code writes under `$CLAUDE_CONFIG_DIR/projects/`) and `agentes_seg`, the union
of their intervals, so the stretch in which two agents ran together counts once.
With the transcript missing or unreadable, the run ends with the same exit code
and the time is marked missing (`agentes: null`, `agentes_ausente`).

Run with `python3 tests/test_cepa_run_agent_times.py`.
"""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common" / "bin"))
from test_cepa_until import (  # noqa: E402
    FAILURES, check, fake_claude, item, ledger_of, build_repo, run_until)
from test_cepa_until_run_branch import WORKS, plan_of  # noqa: E402
import _run_times  # noqa: E402

# main 10:00:00-10:00:30; a qa agent 10:01-10:05 and a reviewer 10:03-10:08,
# overlapping 10:03-10:05. Sum of the three = 30 + 240 + 300 = 570 s; the union
# counts the 120 s overlap once: 30 + (10:01 → 10:08 = 420) = 450 s.
MAIN = ["2026-12-18T13:00:00.000Z", "2026-12-18T13:00:30.000Z"]
QA = ["2026-12-18T13:01:00.000Z", "2026-12-18T13:02:10.000Z", "2026-12-18T13:05:00.000Z"]
REV = ["2026-12-18T13:03:00.000Z", "2026-12-18T13:08:00.000Z"]


def write_transcript(projects, sid, mode="ok"):
    """Lays out a session the way Claude Code does: main file + subagents dir."""
    d = Path(projects) / "-some-project-slug"
    d.mkdir(parents=True, exist_ok=True)
    main = d / f"{sid}.jsonl"
    if mode == "raises":   # reading it raises (IsADirectoryError)
        main.mkdir()
        return main
    if mode == "garbage":
        main.write_text("not json\n{\"type\": \"user\"}\n", encoding="utf-8")
        return main
    main.write_text("".join(json.dumps({"type": "user", "timestamp": t}) + "\n"
                            for t in MAIN) + "garbage line\n", encoding="utf-8")
    sub = d / sid / "subagents"
    sub.mkdir(parents=True, exist_ok=True)
    for name, kind, stamps in (("agent-aaa", "build-solo:qa", QA),
                               ("agent-bbb", "build-solo:pair-reviewer", REV)):
        (sub / f"{name}.jsonl").write_text(
            "".join(json.dumps({"type": "assistant", "timestamp": t}) + "\n"
                    for t in stamps), encoding="utf-8")
        (sub / f"{name}.meta.json").write_text(json.dumps({"agentType": kind}),
                                               encoding="utf-8")
    return main


def test_two_overlapping_agents_each_show_their_time_and_the_total_counts_the_overlap_once():
    with tempfile.TemporaryDirectory() as tmp:
        write_transcript(tmp, "sid-1")
        got = _run_times.agent_times("sid-1", root=tmp)
        agents = got.get("agentes") or []
        by = {a["nome"]: a for a in agents}
        check("três agentes: main e os dois subagentes, pelo agentType",
              sorted(by) == ["build-solo:pair-reviewer", "build-solo:qa", "main"], str(got))
        check("cada agente tem os próprios segundos (main 30, qa 240, revisor 300)",
              [by.get(k, {}).get("segundos") for k in
               ("main", "build-solo:qa", "build-solo:pair-reviewer")] == [30, 240, 300], str(got))
        check("cada agente tem início e fim", all(a.get("inicio") and a.get("fim")
                                                  for a in agents), str(got))
        check("o total conta o trecho sobreposto uma vez (450, não 570)",
              got.get("agentes_seg") == 450, str(got))
        check("nada marcado como ausente", "agentes_ausente" not in got, str(got))


def test_a_missing_or_unreadable_transcript_is_marked_missing_and_never_raises():
    with tempfile.TemporaryDirectory() as tmp:
        none = _run_times.agent_times("nao-existe", root=tmp)
        check("transcrição ausente: agentes null e o motivo",
              none.get("agentes") is None and "missing" in str(none.get("agentes_ausente")),
              str(none))
        write_transcript(tmp, "sid-ruim", mode="garbage")
        bad = _run_times.agent_times("sid-ruim", root=tmp)
        check("transcrição ilegível: agentes null e o motivo",
              bad.get("agentes") is None and "unreadable" in str(bad.get("agentes_ausente")),
              str(bad))
        nodir = _run_times.agent_times("x", root=Path(tmp) / "nao" / "existe")
        check("sem diretório de projetos: ausente, sem exceção",
              nodir.get("agentes") is None, str(nodir))
        check("sem session_id: ausente", _run_times.agent_times(None, root=tmp)["agentes"] is None)
        # A read that RAISES (the transcript path is a directory): the safety net,
        # not the "no timestamp" path, turns it into a missing time.
        (Path(tmp) / "-slug" / "sid-dir.jsonl").mkdir(parents=True)
        raised = _run_times.agent_times("sid-dir", root=tmp)
        check("leitura que lança exceção: ausente, sem derrubar quem chama",
              raised.get("agentes") is None
              and str(raised.get("agentes_ausente")).startswith("transcript unreadable:")
              and "no timestamp" not in str(raised.get("agentes_ausente")), str(raised))


# The fake `claude` writes its session transcript where Claude Code would, keyed by
# the `--session-id` the supervisor passed, then does the work of WORKS.
WRITES_TRANSCRIPT = (
    "sid = ARGS[ARGS.index('--session-id') + 1]\n"
    "_mode = os.environ.get('FAKE_TRANSCRIPT', 'ok')\n"
    "if _mode != 'none':\n"
    "    sys.path.insert(0, os.environ['FAKE_TESTS'])\n"
    "    from test_cepa_run_agent_times import write_transcript\n"
    "    write_transcript(os.path.join(os.environ['CLAUDE_CONFIG_DIR'], 'projects'), sid, _mode)\n"
    + WORKS)


def run_with(tmp, mode):
    root = build_repo(tmp, [item("a1")])
    binv = fake_claude(tmp, WRITES_TRANSCRIPT)
    config = Path(tmp) / "claude-config"
    p, _ = run_until(root, binv, plan_of(root),
                     ["--for", "2h", "--verify", "true", "--no-analysis"],
                     extra_env={"COLUMNS": "100", "CLAUDE_CONFIG_DIR": str(config),
                                "FAKE_TRANSCRIPT": mode,
                                "FAKE_TESTS": str(Path(__file__).resolve().parent)})
    ends = [e for e in ledger_of(root) if e.get("evento") == "item_end"]
    return p, ends


def test_the_run_ledger_keeps_each_agents_time_of_the_item():
    with tempfile.TemporaryDirectory() as tmp:
        p, ends = run_with(tmp, "ok")
        check("um item_end", len(ends) == 1, str(ends))
        end = ends[0] if ends else {}
        agents = end.get("agentes") or []
        check("o item_end do registro traz os três agentes",
              sorted(a.get("nome") for a in agents)
              == ["build-solo:pair-reviewer", "build-solo:qa", "main"], str(end))
        check("cada um com nome, início, fim e segundos",
              all(set(a) >= {"nome", "inicio", "fim", "segundos"} for a in agents), str(end))
        check("e o total com o trecho sobreposto contado uma vez",
              end.get("agentes_seg") == 450, str(end))
        check("o run termina com saída 0", p.returncode == 0, (p.stdout + p.stderr)[-1500:])


def test_without_a_readable_transcript_the_run_ends_the_same_and_the_time_is_missing():
    codes = {}
    for mode in ("ok", "none", "garbage", "raises"):
        with tempfile.TemporaryDirectory() as tmp:
            p, ends = run_with(tmp, mode)
            codes[mode] = p.returncode
            if mode == "ok":
                continue
            end = ends[0] if ends else {}
            check(f"{mode}: o item_end existe e o item fechou",
                  len(ends) == 1 and end.get("status") == "done", str(ends))
            check(f"{mode}: o tempo dos agentes fica marcado como ausente",
                  "agentes" in end and end["agentes"] is None
                  and bool(end.get("agentes_ausente")), str(end))
    check("o mesmo código de saída com e sem transcrição legível",
          len(set(codes.values())) == 1, str(codes))


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"\n{name}")
            fn()
    sys.exit(1 if FAILURES else 0)
