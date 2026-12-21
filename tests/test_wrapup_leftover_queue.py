#!/usr/bin/env python3
"""fb-20261208-5: the proposals a session leaves over go into a Cepa queue, never
into Jira cards.

Declared red test: `common/commands/wrap-up.md` names the queue as the destination
of the leftover proposals, in step 0 (read), in the step 1 plan (one yes), in a new
step `### L2b.` between L2 and L3 (so the handoff can cite it) and in the L8
report; the step runs on the degraded path (branch not session/*) and on the
discard path; and it never offers Jira cards for leftovers.

Two parts:
  - text contracts over wrap-up.md (one check per instruction; CEPA_WRAPUP_MD points
    them at a mutated copy for a proof run);
  - real behaviour in temp repos pinning the facts the md relies on: `add` and
    `write` act on the MAIN clone from a linked worktree, `add` commits by itself,
    `write` does NOT (a new queue is not even staged, so the md orders the commit),
    the refusals the md handles (decision-word titles, 10+ open items, exit 4).

No third-party deps -- run with `python3 tests/test_wrapup_leftover_queue.py`.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
WRAPUP = Path(os.environ.get("CEPA_WRAPUP_MD") or REPO / "common" / "commands" / "wrap-up.md")
QUEUE = REPO / "common" / "bin" / "cepa-queue"
PLAIN = REPO / "common" / "skills" / "plain-report" / "SKILL.md"

ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t", NO_COLOR="1")
failures = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name} {detail}")
        failures.append(name)


def section(text, start_pat, end_pat="\n### "):
    m = re.search(start_pat, text, re.M)
    if not m:
        return ""
    rest = text[m.end():]
    e = re.search(end_pat, rest)
    return text[m.start():m.end() + (e.start() if e else len(rest))]


def norm(t):
    return " ".join(t.split())


def rule(name, text, phrase):
    check(name, phrase in text, f"missing: {phrase!r}")


wu = WRAPUP.read_text(encoding="utf-8")
step0 = norm(section(wu, r"^### 0\."))
plan = norm(section(wu, r"^### 1\. "))
l2b = norm(section(wu, r"^### L2b\.", r"\n### |\n---\n"))
l8 = norm(section(wu, r"^### L8\. Report", r"\n---\n|\n## "))
purpose = norm(section(wu, r"^## Purpose", r"\n## "))
discard = norm(section(wu, r"^## Discard path", r"\n## "))
b0 = step0.find("- **Leftover proposals, read-only here (never blocks):**")
b0_end = step0.find("- **", b0 + 5) if b0 >= 0 else -1
left0 = step0[b0:b0_end] if b0 >= 0 and b0_end > b0 else ""
CQ = 'python3 "${CLAUDE_PLUGIN_ROOT}/bin/cepa-queue"'

print("text: where the step sits")
l2_at, l3_at, l4_at = (wu.find(h) for h in ("### L2. Commit", "### L3. Handoff", "### L4."))
l2b_at = wu.find("### L2b.")
check("a `### L2b.` heading exists", l2b_at >= 0)
check("it sits after L2 and before L3 (the handoff can cite the queue)",
      0 < l2_at < l2b_at < l3_at < l4_at, f"{l2_at} {l2b_at} {l3_at} {l4_at}")

print("text: step 0 reads the proposals")
check("step 0 has its own leftover-proposals bullet", bool(left0))
rule("what counts: implement, not implemented, not refused", left0,
     "work to implement that came up in the session, was not implemented and that the "
     "owner did not refuse")
rule("not invented by the agent for the occasion", left0,
     "not invented by the agent for the occasion")
rule("none is said as none", left0, 'None \u2192 "none".')
rule("ONE destination queue", left0, "Pick ONE destination queue")
rule("the open single-track queue the proposals belong to", left0,
     "the open single-track queue of this repo the proposals belong to")
rule("otherwise a new queue with a free name, checked", left0,
     f'otherwise a new queue under a free name (`{CQ} check-name <name> --repo .`')
rule("an existing queue is not a free name for a NEW queue", left0,
     "a name that already is a queue answers free, but then it is the existing-queue case")
rule("nothing is written here", left0, "Nothing is written here; the write is L2b.")
rule("it runs on every path", left0, "Runs on every path, the degraded one and `--discard` included.")
rule("the degraded path still queues the proposals", step0,
     "The leftover-proposals queue (L2b) runs there too.")

print("text: the plan")
rule("the plan shows the queue name and the titles, or none", plan,
     "1b. leftover proposals \u2192 queue <name> (new | existing): <title-a>, <title-b> (or: none)")
check("the plan line sits between `1. commit` and `2. handoff` (L2b runs before L3)",
      0 <= plan.find("1. commit") < plan.find("1b. leftover") < plan.find("2. handoff"),
      f"{plan.find('1. commit')} {plan.find('1b. leftover')} {plan.find('2. handoff')}")
rule("the same yes covers it, and the owner can strike items", plan,
     "The same yes covers it, and the owner can strike items from that line.")
rule("the discard example shows it too", norm(section(plan, r"Discard example:", r"\*\*Wait")),
     "leftover proposals \u2192 queue <name>: <title-a>, <title-b> (or: none)")

print("text: L2b, the write")
check("L2b exists", bool(l2b))
rule("no proposals: nothing to do", l2b, "No proposals: nothing to do here.")
rule("All proposals go into ONE queue", l2b, "All proposals go into ONE queue.")
rule("existing queue: add per proposal, through the plugin bin", l2b,
     f"`{CQ} add <name> <id> --title '<title>' --why '<why>' --repo .` per proposal")
rule("session text goes in single quotes; an apostrophe is reworded or replaced", l2b,
     "An apostrophe in the text is reworded, replaced by \u2019 or written as `'\\''`.")
rule("add commits the queue by itself", l2b, "`add` commits only the queue by itself.")
rule("new queue: write from a file outside the repo", l2b,
     f'`{CQ} write <name> --items <file> --source "wrap-up" --repo .` with the file outside the repo')
rule("every item carries human_pending: null", l2b,
     "every item carries `human_pending: null` (the key is mandatory, `null` is the value)")
rule("write never commits and a new queue is not even staged", l2b,
     "`write` never commits, and a new queue is not even staged: it prints no commit command")
rule("the commit the md orders: add -f then commit, path-limited", l2b,
     'git -C <root> add -f -- .claude/queues/<name>/queue.yaml && git -C <root> commit -m '
     '"wrap-up: queue <name>" -- .claude/queues/<name>/queue.yaml')
rule("why -f: host repos ignore .claude/", l2b, "`-f` because host repos ignore `.claude/`.")
rule("from a linked worktree the queue lives in the main clone", l2b,
     "The queue lives in the main clone: `add` and `write` act on `<root>` whatever `--repo` says")
rule("the commit lands on the branch <root> has and is not pushed", l2b,
     "on whatever branch `<root>` has checked out. It goes out with the L6 push when that "
     "branch is `<base>`; otherwise this wrap-up does not push it.")
rule("a proposal that already is a card uses its key as the id", l2b,
     "A proposal that already is a card uses its key as the id.")
rule("never Jira cards for leftovers, never offered", l2b,
     "Never create, or offer to create, Jira cards for leftovers, even with `board-flow.yaml` present")
rule("a card only on the owner's request, through capture", l2b,
     "only when the owner asked for it in this session, through `/board-flow:capture`")
rule("decision-word titles are refused", l2b, "A title that opens with a decision word")
rule("... and the way out", l2b, "`--answer` and `--question`")
rule("10+ open items need blocks or --no-blocks", l2b, "10 or more open items")
rule("... the md picks --no-blocks", l2b, "`--no-blocks`")
rule("ids: read the ids already queued, slug or next free id", l2b,
     "read the ids already in the queue; take a short descriptive slug or the next free id")
rule("add exit 4: compare, same work skips, different work retries", l2b,
     "On `add` exit 4 (the id is already queued), compare with the queued item: same work "
     "-> skip; different work -> retry with a free id.")
rule("exit 4 of write means something else", l2b,
     "`write` exit 4 means something else; a new queue never hits it")
check("the old blanket 'exit 4 is fine: skip' is gone", "is fine: skip" not in l2b)
rule("session text is never pasted into the shell", l2b,
     "never inside `$(...)`, backticks or a double-quoted string")
rule("a failure is one L8 line and never stops the wrap-up", l2b,
     "A failure is one line in the L8 report and never stops the wrap-up")
rule("... and the proposals go into the handoff NOTE", l2b,
     "the proposals then go into the handoff NOTE")
rule("runs on the degraded path too", l2b, "Runs on the degraded path (branch not `session/*`)")
rule("runs on the discard path too", l2b, "and on the `--discard` path")
check("the file never calls the cepa-plan shim", "bin/cepa-plan" not in wu)

print("text: discard path, summary, L8, plain-report")
rule("discard path queues them before dropping the branch", discard,
     "1b. **Queue the leftover proposals** exactly as L2b")
rule("they outlive the thrown-away branch", discard, "the proposals outlive the branch")
rule("discard: an L2b failure forces the handoff with the proposals", discard,
     "A failure is one line in the report and forces writing the handoff (step 2) with "
     "the proposals in it, so nothing is lost.")
rule("discard report carries the queue line of L8", discard,
     "the `queue: <name> (new | existing): <id> <title>, ...` line of L8")
rule("the purpose says both paths queue the leftovers", purpose,
     "Both paths also queue the proposals the session left over (L2b)")
rule("L8: a queue line, information not a question", l8,
     "`queue: <name> (new | existing): <id> <title>, ...`")
rule("L8: nothing when there were no proposals, one line on failure", l8,
     "nothing when there were no proposals; one line saying L2b failed")
rule("L8: work to implement goes to the queue", l8, "work to implement goes to the queue (L2b)")
rule("L8: a loose note goes to the handoff NOTE or the BACKLOG", l8,
     "a loose note goes INTO the handoff NOTE or the BACKLOG")
rule("L8: a complaint about Cepa goes to cepa-feedback", l8,
     "a complaint about Cepa goes to `cepa-feedback add`")
check("plain-report does not say leftovers become Jira cards",
      "card" not in section(PLAIN.read_text(encoding="utf-8"), r"^## Depois do wrap-up", r"\n## ").lower())

print("text: every remaining instruction of the card, as its whole clause")
rule("purpose: leftovers go into a queue, never into Jira cards", purpose,
     "work to implement that came up and was not built goes into a Cepa queue, never into Jira cards.")
rule("step 0: the queue file, not _archive, with an open item", left0,
     "(`<root>/.claude/queues/<name>/queue.yaml`, not `_archive`, with an item that is not "
     "`done`/`dropped`)")
rule("step 0: exit 3 is a waves plan, and the plan shows it", left0,
     "; exit 3 is a waves plan, pick another name). Shown in the plan of step 1.")
rule("plan: the leftover line is not a question", plan,
     "The leftover-proposals line is not a question. The same yes covers it, and the owner "
     "can strike items from that line.")
rule("L2b: the one queue is the one the plan named, minus what was struck", l2b,
     "It is the one the plan named, minus what the owner struck.")
rule("L2b: the item enters at the end, not prioritized", l2b,
     'The item enters at the end, "ainda n\u00e3o priorizado".')
rule("L2b: the items file is outside the repo (mktemp)", l2b,
     "write the items as a JSON list in a file outside the repo (`mktemp`),")
rule("L2b: the item shape", l2b, "each `{id, title, why, human_pending: null}`;")
rule("L2b: the path-limited commit takes nothing else", l2b,
     "`-f` because host repos ignore `.claude/`. The path-limited commit takes nothing else.")
rule("L2b: this worktree stays untouched, <root> clean for L4", l2b,
     "This worktree stays untouched and `<root>` stays clean for the check of L4.")
rule("L2b: the branch is named in the L8 line when it is not <base>", l2b,
     "Name that branch in the L8 line when it is not `<base>`.")
rule("L2b: ids are never <name>-1 blindly", l2b,
     "take a short descriptive slug or the next free id, never `<name>-1` blindly.")
rule("L2b: a card only on request, through capture, nothing more", l2b,
     "A card exists only when the owner asked for it in this session, through "
     "`/board-flow:capture`.")
rule("L2b: a decision-word title is refused by add and write", l2b,
     "A title that opens with a decision word (decidir, escolher, definir se, decide, "
     "choose...) is refused by `add` and `write` without the owner's answer or the closed question.")
rule("L2b: the ways out of a decision-word refusal", l2b,
     "Reword it as the work when it is work; otherwise `--answer` and `--question` (`add`), "
     "or `owner_answers` in the items file, or the closed question (`--human-pending`, "
     "`--question`, `--if-yes`, `--if-no`).")
rule("L2b: --no-blocks because the owner asked for no division", l2b,
     "pass `--no-blocks` (the owner did not ask for a division).")
rule("L8: the queue line only when L2b queued, branch named, failure one line", l8,
     "Also, when L2b queued something, `queue: <name> (new | existing): <id> <title>, ...` "
     "(branch named as in L2b when it is not `<base>`), nothing when there were no proposals; "
     "one line saying L2b failed.")
rule("L8: parked items go where they belong during L2b/L3, not after the landing", l8,
     "goes where it belongs during L2b/L3, never into a question after the landing: work to "
     "implement goes to the queue (L2b);")
rule("discard 1b: same plan line, same yes, queued before the worktree goes", discard,
     "1b. **Queue the leftover proposals** exactly as L2b (same plan line, same yes): the "
     "proposals outlive the branch, so they are queued before the worktree is thrown away.")
d1, d1b, d3 = (discard.find(k) for k in ("1. Show what would be lost", "1b. **Queue",
                                         "3. **Defer the removal"))
check("discard 1b sits after step 1 and before step 3", 0 <= d1 < d1b < d3, f"{d1} {d1b} {d3}")
rule("discard report: the queue line of L8 only when L2b queued something", discard,
     "It carries the `queue: <name> (new | existing): <id> <title>, ...` line of L8 when L2b "
     "queued something.")

print("behaviour: the commands the md orders, in temp repos")


def git(root, *args, check_rc=True):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                          text=True, env=ENV, check=check_rc).stdout


def cq(cwd, *args):
    return subprocess.run([sys.executable, str(QUEUE), *args], capture_output=True,
                          text=True, cwd=cwd, env=ENV, timeout=60)


def shq(s):
    """Single-quote `s` for sh, the apostrophe as '\\'' (what the md says)."""
    return "'" + s.replace("'", "'\\''") + "'"


def item(i, **kw):
    d = {"id": i, "title": f"Proposal {i}", "why": "proposal of the agent, accepted by the owner",
         "human_pending": None}
    d.update(kw)
    return d


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp).resolve()
    main = tmp / "main"
    main.mkdir()
    git(main, "init", "-q", "-b", "main", ".")
    (main / "README").write_text("x\n")
    (main / ".gitignore").write_text(".claude/\n")  # the host repos ignore .claude/
    git(main, "add", "-A")
    git(main, "commit", "-qm", "base")
    wt = tmp / "session-wt"
    git(main, "worktree", "add", "-q", "-b", "session/z", str(wt))
    items_file = tmp / "items.json"  # outside the repo, as the md orders

    p = cq(wt, "check-name", "sobra", "--repo", ".")
    check("check-name: a free name answers 0", p.returncode == 0, p.stdout + p.stderr)

    items_file.write_text(json.dumps([item("sobra-1"), item("sobra-2")]))
    p = cq(wt, "write", "sobra", "--items", str(items_file), "--source", "wrap-up", "--repo", ".")
    q = main / ".claude/queues/sobra/queue.yaml"
    check("write from the linked worktree lands in the MAIN clone",
          p.returncode == 0 and q.is_file() and not (wt / ".claude/queues").exists(),
          p.stdout + p.stderr)
    check("write prints no commit command and stages nothing for a new queue",
          "commit" not in p.stdout and not git(main, "diff", "--cached", "--name-only").strip(),
          p.stdout)
    check("the queue is ignored by the repo (hence `add -f`)",
          git(main, "check-ignore", ".claude/queues/sobra/queue.yaml", check_rc=False).strip() != "")
    rel = ".claude/queues/sobra/queue.yaml"
    git(main, "add", "-f", "--", rel)
    git(main, "commit", "-qm", "wrap-up: queue sobra", "--", rel)
    check("the commit the md orders leaves the main clone clean",
          git(main, "status", "--porcelain") == "", git(main, "status", "--porcelain"))
    check("... and the linked worktree untouched", git(wt, "status", "--porcelain") == "")
    p = cq(wt, "check-name", "sobra", "--repo", ".")
    check("an existing queue still answers free (the md treats it as the existing case)",
          p.returncode == 0)

    # the md's own `add` template, extracted and filled, through a real shell
    m = re.search(r"`(python3 \"\$\{CLAUDE_PLUGIN_ROOT\}/bin/cepa-queue\" add [^`]*)`", l2b)
    check("the add template is extractable from the md", bool(m))
    if m:
        evil = tmp / "X"
        title = f"Fix $(touch {evil}) and `touch {evil}` end"
        cmd = (m.group(1).replace("<name>", "sobra").replace("<id>", "sobra-9")
               .replace("'<title>'", shq(title)).replace("'<why>'", shq("why $(touch %s)" % evil)))
        env = dict(ENV, CLAUDE_PLUGIN_ROOT=str(REPO / "common"))
        p = subprocess.run(["sh", "-c", cmd], cwd=wt, env=env, capture_output=True, text=True)
        check("the md's add command accepts the session text", p.returncode == 0,
              p.stdout + p.stderr)
        check("the text is stored literally and nothing was executed",
              not evil.exists() and f"$(touch {evil})" in q.read_text(encoding="utf-8"),
              str(evil.exists()))
        # an apostrophe, written as the md says ('\'')
        cmd2 = (m.group(1).replace("<name>", "sobra").replace("<id>", "sobra-8")
                .replace("'<title>'", shq("It's fine")).replace("'<why>'", shq("w")))
        p = subprocess.run(["sh", "-c", cmd2], cwd=wt, env=env, capture_output=True, text=True)
        check("an apostrophe written as '\\'' survives", p.returncode == 0
              and "It's fine" in q.read_text(encoding="utf-8"), p.stdout + p.stderr)

    before = git(main, "rev-parse", "HEAD")
    p = cq(wt, "add", "sobra", "sobra-3", "--title", "Third proposal", "--why", "because",
           "--repo", ".")
    check("add from the linked worktree writes and commits in the main clone",
          p.returncode == 0 and "commit" in p.stdout and git(main, "rev-parse", "HEAD") != before
          and git(main, "status", "--porcelain") == "", p.stdout + p.stderr)
    check("... and its `why` carries the not-prioritized phrase",
          "ainda não priorizado" in q.read_text(encoding="utf-8"))
    p = cq(wt, "add", "sobra", "sobra-3", "--title", "Third proposal", "--why", "because",
           "--repo", ".")
    check("add of an id already queued exits 4", p.returncode == 4, f"{p.returncode} {p.stdout}")

    p = cq(wt, "add", "sobra", "sobra-3", "--title", "Another, different work", "--why", "w",
           "--repo", ".")
    check("add of a colliding id with a different title exits 4",
          p.returncode == 4, f"{p.returncode} {p.stdout}")
    check("... and leaves the old item untouched",
          "Third proposal" in q.read_text(encoding="utf-8")
          and "Another, different work" not in q.read_text(encoding="utf-8"))
    p = cq(wt, "add", "sobra", "sobra-3b", "--title", "Another, different work", "--why", "w",
           "--repo", ".")
    check("a free id then adds the new one", p.returncode == 0
          and "Another, different work" in q.read_text(encoding="utf-8"), p.stdout + p.stderr)

    p = cq(wt, "add", "sobra", "sobra-4", "--title", "Decidir o formato", "--why", "w", "--repo", ".")
    check("add refuses a title that opens with a decision word", p.returncode == 2
          and "--answer" in p.stderr, p.stderr[:200])
    p = cq(wt, "add", "sobra", "sobra-4", "--title", "Decidir o formato", "--why", "w",
           "--answer", "PDF", "--question", "O formato e PDF?", "--repo", ".")
    check("add takes it with --answer and --question", p.returncode == 0, p.stdout + p.stderr)

    items_file.write_text(json.dumps([item("dec-1", title="Decidir o formato")]))
    p = cq(wt, "write", "dec", "--items", str(items_file), "--repo", ".")
    check("write refuses a decision-word title too", p.returncode == 2 and not
          (main / ".claude/queues/dec").exists(), p.stderr[:200])

    items_file.write_text(json.dumps([item(f"big-{i}") for i in range(11)]))
    p = cq(wt, "write", "big", "--items", str(items_file), "--repo", ".")
    check("write wants blocks or --no-blocks from 10 open items",
          p.returncode == 2 and "--no-blocks" in p.stderr, p.stderr[:200])
    p = cq(wt, "write", "big", "--items", str(items_file), "--no-blocks", "--repo", ".")
    check("--no-blocks writes them", p.returncode == 0, p.stdout + p.stderr)

print()
if failures:
    print(f"{len(failures)} FAIL")
    sys.exit(1)
print("todos ok")
