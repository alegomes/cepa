#!/usr/bin/env python3
"""Closing an open point of an item already `done` records only the point.

The case (fb-20261209-7, BACKLOG.md): CS-2 closed `done` with an open point that
CS-12 later resolved. `finish --resolve-open-point` went through the whole
`finish`: refused without `--supervisor` as a second finish, and with it the
delivery's `evidence` and `head_commit` were overwritten.

Run: python3 tests/test_cepa_queue_resolve_point_on_done.py
"""
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import build_repo, item  # noqa: E402
from test_cepa_plan_discovered_pending import (  # noqa: E402
    P1, P2, check, cli, commit_all, item_of, FAILURES)

EVIDENCE = "delivered in commit abc, build green"
HOW = "CS-12 resolved it"


def done_item(points=True):
    it = item("a1", "done")
    it.update(
        evidence=EVIDENCE, human_pending="approve the PR by hand",
        route_kind="owner-task", owner_question="Is the PR approved?",
        owner_summary={"pedido": "read the batch", "se_sim": "nothing else"},
        decisions=[{"texto": "skip inactive ones", "commit": "0" * 40}])
    if points:
        it["pendencias"] = [
            {"texto": t, "aberta_em": "2026-12-01", "resolvida_em": None}
            for t in (P1, P2)]
    return it


def repo_with_done(tmp, points=True):
    """A done item, HEAD moved past its head_commit, a dirty tree, and every
    delivery gate armed (validation missing, EMPTY build, red quick check)."""
    root = build_repo(tmp, [done_item(points), item("a2")])
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, check=True,
                          capture_output=True, text=True).stdout.strip()
    plan_file = root / ".claude" / "programs" / "fila" / "plan.yaml"
    plan = yaml.safe_load(plan_file.read_text())
    plan["items"][0]["head_commit"] = head
    plan_file.write_text(yaml.safe_dump(plan, allow_unicode=True))
    (root / ".claude" / "topology").write_text("build-hex\n")
    (root / ".claude" / "last-build.json").write_text(
        '{"status": "EMPTY", "command": "pytest -k nothing"}')
    (root / ".claude" / "quick-check").write_text("exit 1\n")
    commit_all(root, "moved on")
    (root / "dirty.txt").write_text("not committed\n")
    return root


def plan_of(root):
    return yaml.safe_load(
        (root / ".claude" / "programs" / "fila" / "plan.yaml").read_text())


def without_points(it):
    return {k: v for k, v in it.items() if k != "pendencias"}


def resolve(root, *extra, number="1", evidence=HOW, status="done"):
    return cli(root, "finish", "fila", "a1", "--status", status,
               "--evidence", evidence, "--resolve-open-point", number, *extra)


def test_resolve_records_only_the_point():
    for label, extra in (("plain", ()), ("--supervisor", ("--supervisor",))):
        with tempfile.TemporaryDirectory() as tmp:
            root = repo_with_done(tmp)
            before, other = item_of(root), item_of(root, "a2")
            p = resolve(root, *extra)
            out = p.stdout
            check(f"{label}: resolving the 1st point exits 0", p.returncode == 0,
                  p.stderr + out)
            after = item_of(root)
            check(f"{label}: nothing but `pendencias` changed on the item",
                  without_points(after) == without_points(before), str(after))
            check(f"{label}: the other item is untouched",
                  item_of(root, "a2") == other)
            first, second = after["pendencias"]
            check(f"{label}: point 1 closed with the evidence as how",
                  bool(first.get("resolvida_em")) and first.get("como") == HOW,
                  str(first))
            check(f"{label}: point 2 untouched", second == before["pendencias"][1],
                  str(second))
            check(f"{label}: output names the point, what was kept and what is open",
                  P1 in out and "evidência" in out and "commit" in out
                  and "mantidos" in out and "1 pendência(s) aberta(s)" in out, out)

            p = resolve(root, *extra, evidence="cost accepted")
            after = item_of(root)
            check(f"{label}: then 1 is the other point, and it closes",
                  p.returncode == 0
                  and after["pendencias"][1].get("como") == "cost accepted"
                  and after["pendencias"][0]["como"] == HOW, p.stderr + str(after))
            check(f"{label}: item still equal besides `pendencias`",
                  without_points(after) == without_points(before), str(after))
            check(f"{label}: output says none is left open",
                  "0 pendência(s) aberta(s)" in p.stdout, p.stdout)


def test_refusals_write_nothing():
    with tempfile.TemporaryDirectory() as tmp:
        root = repo_with_done(tmp)
        before = plan_of(root)

        def refused(name, p, *mentions):
            check(f"{name}: exit 2", p.returncode == 2, p.stdout + p.stderr)
            check(f"{name}: says why", all(m in p.stderr for m in mentions),
                  p.stderr)
            check(f"{name}: nothing written", plan_of(root) == before,
                  str(item_of(root)))

        for extra in ((), ("--supervisor",)):
            refused(f"empty evidence {extra}", resolve(root, *extra, evidence="  "),
                    "evidência")
            refused(f"unknown number {extra}", resolve(root, *extra, number="3"),
                    "--resolve-open-point 3")
        refused("number zero", resolve(root, number="0"), "--resolve-open-point 0")
        for flag, value in (
                ("--open-point", "another one"),
                ("--owner-decision", "Do we read the batch again?"),
                ("--decision", "skip them"),
                ("--decision-commit", "abc"),
                ("--human-pending", "look at it"),
                ("--human-pending", ""),
                ("--route-kind", "owner-task"),
                ("--question", "Is it fine?"),
                ("--asked", "x"), ("--ready", "x"), ("--blocker", "x"),
                ("--if-yes", "x"), ("--if-no", "x"),
                ("--if-yes-item", "none"), ("--if-no-item", "none"),
                ("--wait-for", "a2")):
            refused(f"{flag} {value!r}", resolve(root, flag, value), flag)
        for flag in ("--if-yes-item-needs-owner", "--if-no-item-needs-owner"):
            refused(flag, resolve(root, flag), flag)
        refused("two extra flags are both named",
                resolve(root, "--question", "Ok?", "--open-point", "z"),
                "--question", "--open-point")


def test_second_finish_and_other_statuses_stay():
    with tempfile.TemporaryDirectory() as tmp:
        root = repo_with_done(tmp)
        (root / "dirty.txt").unlink()
        (root / ".claude" / "topology").unlink()
        (root / ".claude" / "last-build.json").unlink()
        commit_all(root, "clean")
        before = item_of(root)
        p = cli(root, "finish", "fila", "a1", "--status", "done", "--evidence", "x")
        check("second done finish is refused and points to --resolve-open-point",
              p.returncode == 2 and "já está `done`" in p.stderr
              and "--resolve-open-point N" in p.stderr, p.stderr)
        for status in ("pending", "blocked"):
            extra = ("--blocker", "the server is down") if status == "blocked" else ()
            p = resolve(root, *extra, status=status)
            check(f"--status {status} on a done item stays refused",
                  p.returncode == 2 and "já está `done`" in p.stderr, p.stderr)
        check("evidence and points intact",
              without_points(item_of(root)).get("evidence") == EVIDENCE
              and item_of(root)["pendencias"] == before["pendencias"])
        p = resolve(root, "--supervisor", status="pending")
        check("--supervisor to pending still goes through the whole finish",
              p.returncode == 0 and item_of(root)["status"] == "pending"
              and item_of(root)["evidence"].startswith(HOW), p.stderr)

    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [done_item(points=False)])
        p = cli(root, "finish", "fila", "a1", "--status", "done", "--evidence", "x")
        check("without open points the refusal does not mention the flag",
              p.returncode == 2 and "--resolve-open-point" not in p.stderr, p.stderr)


def test_commit_flag_commits_the_queue():
    with tempfile.TemporaryDirectory() as tmp:
        root = repo_with_done(tmp)
        p = resolve(root, "--commit")
        log = subprocess.run(["git", "show", "--name-only", "--format=%s", "HEAD"],
                             cwd=root, capture_output=True, text=True).stdout
        check("--commit commits only the queue file",
              p.returncode == 0 and "plan.yaml" in log and "dirty.txt" not in log
              and "a1" in log, p.stdout + p.stderr + log)


def test_not_done_item_keeps_the_whole_finish():
    with tempfile.TemporaryDirectory() as tmp:
        it = done_item()
        it.update(status="pending", human_pending=None)
        root = build_repo(tmp, [it])
        (root / "dirty.txt").write_text("x\n")
        p = resolve(root)
        check("not done: a dirty tree still refuses", p.returncode == 2
              and "árvore limpa" in p.stderr, p.stderr)
        commit_all(root, "clean")
        p = resolve(root)
        after = item_of(root)
        check("not done: finish records status, evidence and head_commit",
              p.returncode == 0 and after["status"] == "done"
              and after["evidence"] == HOW and after.get("head_commit")
              and after["pendencias"][0].get("resolvida_em"),
              p.stderr + str(after))


def test_resolve_picks_the_item_by_id():
    with tempfile.TemporaryDirectory() as tmp:
        second = done_item()
        second["id"] = "a2"
        root = build_repo(tmp, [done_item(), second])
        first_before, before = item_of(root), item_of(root, "a2")
        p = cli(root, "finish", "fila", "a2", "--status", "done",
                "--evidence", HOW, "--resolve-open-point", "1")
        after = item_of(root, "a2")
        check("second done item: its point closes",
              p.returncode == 0 and after["pendencias"][0].get("como") == HOW,
              p.stderr + str(after))
        check("second done item: nothing else changed on it",
              without_points(after) == without_points(before)
              and after["pendencias"][1] == before["pendencias"][1], str(after))
        check("second done item: the first one is left equal",
              item_of(root) == first_before, str(item_of(root)))


def test_unknown_id_and_unreadable_queue_are_refused():
    def refused(name, p, mention):
        check(f"{name}: exit 2", p.returncode == 2, p.stdout + p.stderr)
        check(f"{name}: clear message, no traceback",
              mention in p.stderr and "Traceback" not in p.stderr, p.stderr)

    with tempfile.TemporaryDirectory() as tmp:
        root = repo_with_done(tmp)
        before = plan_of(root)
        refused("unknown id", cli(
            root, "finish", "fila", "zz9", "--status", "done",
            "--evidence", HOW, "--resolve-open-point", "1"), "zz9")
        check("unknown id: nothing written", plan_of(root) == before)

    # no gates armed: the validation gate would refuse before the queue is read
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [done_item()])
        plan_file = root / ".claude" / "programs" / "fila" / "plan.yaml"
        for label, content in (("invalid YAML", b"items: [unclosed\n"),
                               ("not UTF-8", b"\xff\xfe\x00")):
            plan_file.write_bytes(content)
            refused(f"{label} queue", resolve(root), "ilegível")
            check(f"{label} queue: file left as it was",
                  plan_file.read_bytes() == content)


def test_hint_only_for_done_item_asked_done():
    for item_status, asked in (("dropped", "done"), ("done", "pending")):
        with tempfile.TemporaryDirectory() as tmp:
            it = done_item()
            it["status"] = item_status
            root = build_repo(tmp, [it])
            p = cli(root, "finish", "fila", "a1", "--status", asked,
                    "--evidence", "x")
            check(f"{item_status} item, --status {asked}: refused without the hint",
                  p.returncode == 2 and f"já está `{item_status}`" in p.stderr
                  and "--resolve-open-point" not in p.stderr, p.stderr)


def test_resolve_finds_an_integer_id():
    with tempfile.TemporaryDirectory() as tmp:
        it = done_item()
        it["id"] = 7
        root = build_repo(tmp, [it])
        before = plan_of(root)["items"][0]
        p = cli(root, "finish", "fila", "7", "--status", "done",
                "--evidence", HOW, "--resolve-open-point", "1")
        after = plan_of(root)["items"][0]
        check("integer id: its point closes",
              p.returncode == 0 and after["pendencias"][0].get("como") == HOW,
              p.stderr + str(after))
        check("integer id: nothing else changed on it",
              without_points(after) == without_points(before)
              and after["pendencias"][1] == before["pendencias"][1], str(after))


def test_other_mode_with_items_is_refused():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [done_item()])
        plan_file = root / ".claude" / "programs" / "fila" / "plan.yaml"
        plan = plan_of(root)
        plan["mode"] = "parallel-waves"
        plan_file.write_text(yaml.safe_dump(plan, allow_unicode=True))
        content = plan_file.read_bytes()
        p = resolve(root)
        check("parallel-waves with items: exit 3", p.returncode == 3,
              p.stdout + p.stderr)
        check("parallel-waves with items: file left as it was",
              plan_file.read_bytes() == content, p.stdout)


def main():
    for t in (test_resolve_records_only_the_point, test_refusals_write_nothing,
              test_second_finish_and_other_statuses_stay,
              test_commit_flag_commits_the_queue,
              test_not_done_item_keeps_the_whole_finish,
              test_resolve_picks_the_item_by_id,
              test_unknown_id_and_unreadable_queue_are_refused,
              test_hint_only_for_done_item_asked_done,
              test_resolve_finds_an_integer_id,
              test_other_mode_with_items_is_refused):
        print(t.__name__)
        t()
    if FAILURES:
        print(f"\n{len(FAILURES)} falha(s)")
        return 1
    print("\nok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
