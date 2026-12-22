#!/usr/bin/env python3
"""Rebuilds docs/assets/flow-data.csv and prints the figures of the README's
"What the gates caught on a real project", counting tracker cards and queue
items in ONE total.

  python3 docs/assets/collect_numbers.py --workspace ~/coding/acme --board board.json \\
      --card-prefix ACME- --repo-prefix acme- --since 2026-07-13 --until 2026-12-21

--board is an export of the tracker: a JSON list of {key, created, status,
resolutiondate}. The CSV gets dates only: no keys, titles or client names.
Needs PyYAML and git.

What counts as one piece of work:
  - a tracker card, once, wherever it appears (board, queue or ledger);
  - a queue item that is not a card, once per (id, title): an item copied to the
    queue of another repo is the same work. Done in any copy is done.
Dates of a queue item: created = first commit or run that shows it; resolved =
last run that closed it, else the first commit that shows it closed. An open
item with no date anywhere enters on the last day; a done or dropped one with no
date is left out (both are printed as "undated").
--since bounds the proof figures only; the CSV keeps every row up to --until.
Proof figures come from the ledger (proof_verdict / proof_block), one line per
card, or per queue item (id, title): the verdicts of its copies in several repos
form one line, in time order. An event names only (repo, id); if that repo has
the id in several queues with different titles, the event cannot tell which, and
goes to the first one not dropped, in queue file path order (then the order
inside the file). Events with an empty or missing repo are ignored: test scripts
wrote them, hundreds in a burst for a made-up card. Ids that are neither card
nor queue item are not counted. A card seen only in the ledger enters the proof
figures, not the CSV.
"""
import argparse
import csv
import glob
import json
import subprocess
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
HERE = Path(__file__).resolve().parent


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True).stdout


def read_queue(path, workspace):
    """[{repo, id, title, status, created, resolved}] of one queue.yaml."""
    repo = path.relative_to(workspace).parts[0]
    root, name = workspace / repo, path.parent.name
    items = (yaml.load(path.read_text(), LOADER) or {}).get("items") or []
    seen, closed, run_done = {}, {}, {}
    for f in path.parent.glob("until/*.jsonl"):
        for line in f.read_text(errors="replace").splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            k, day = str(e.get("id")), str(e.get("quando", ""))[:10]
            if not e.get("id") or not day:
                continue
            seen[k] = min(seen.get(k, day), day)
            if e.get("evento") == "item_end" and e.get("status") == "done":
                run_done[k] = max(run_done.get(k, day), day)
    paths = {f".claude/queues/{name}/queue.yaml", f".claude/programs/{name}/plan.yaml",
             str(path.relative_to(root))}
    for p in paths:
        for line in reversed(git(root, "log", "--all", "--format=%H %ad", "--date=short", "--", p).splitlines()):
            sha, day = line.split()
            try:
                old = yaml.load(git(root, "show", f"{sha}:{p}"), LOADER) or {}
            except yaml.YAMLError:
                continue
            for i in old.get("items") or []:
                k = str(i.get("id"))
                seen[k] = min(seen.get(k, day), day)
                if i.get("status") in ("done", "dropped"):
                    closed[k] = min(closed.get(k, day), day)
    return [{"repo": repo, "id": str(i["id"]), "title": i.get("title"), "status": i.get("status"),
             "created": seen.get(str(i["id"])),
             "resolved": run_done.get(str(i["id"])) or closed.get(str(i["id"]))} for i in items]


def merge(copies):
    """One piece of work out of its copies in several queues."""
    done = [c for c in copies if c["status"] == "done"]
    live = [c for c in copies if c["status"] != "dropped"]
    pick = done or live or copies
    outcome = "done" if done else "open" if live else "discarded"
    created = min((c["created"] for c in copies if c["created"]), default=None)
    resolved = max((c["resolved"] for c in pick if c["resolved"]), default=None)
    return created, outcome, resolved if outcome != "open" else None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workspace", type=Path, required=True)
    ap.add_argument("--board", type=Path, required=True)
    ap.add_argument("--card-prefix", required=True)
    ap.add_argument("--repo-prefix", required=True)
    ap.add_argument("--discarded", default="Descartados", help="board status that means discarded")
    ap.add_argument("--telemetry", type=Path, default=Path.home() / ".claude" / "cepa-telemetry")
    ap.add_argument("--since", required=True, help="first day of the proof figures")
    ap.add_argument("--until", required=True, help="last day of both")
    ap.add_argument("--out", type=Path, default=HERE / "flow-data.csv")
    a = ap.parse_args()
    ws = a.workspace.expanduser().resolve()

    work = {}  # card key or (id, title) -> (created, outcome, resolved)
    for b in json.loads(a.board.read_text()):
        out = "discarded" if b["status"] == a.discarded else "done" if b["resolutiondate"] else "open"
        work[b["key"]] = (b["created"][:10], out, (b["resolutiondate"] or "")[:10] or None)
    on_board = len(work)

    paths = sorted(Path(p) for p in glob.glob(f"{ws}/{a.repo_prefix}*/.claude/queues/**/queue.yaml", recursive=True))
    with ThreadPoolExecutor(8) as pool:
        queued = [i for its in pool.map(lambda p: read_queue(p, ws), paths) for i in its]
    copies, ids = defaultdict(list), {}  # ids: (repo, id) -> (id, title)
    for i in queued:
        if i["id"].startswith(a.card_prefix):
            if i["id"] not in work:
                copies[i["id"]].append(i)
        else:
            copies[(i["id"], i["title"])].append(i)
    for i in sorted(queued, key=lambda i: i["status"] == "dropped"):  # stable sort
        ids.setdefault((i["repo"], i["id"]), (i["id"], i["title"]))
    off_board = sum(isinstance(k, str) for k in copies)
    work.update({k: merge(v) for k, v in copies.items()})

    rows, undated = [], Counter()
    for created, out, resolved in work.values():
        if not created or (out != "open" and not resolved):
            undated[out] += 1
            if out != "open":
                continue
            created = a.until
        if created > a.until:
            continue
        if resolved and resolved > a.until:
            out, resolved = "open", None
        rows.append((created, out, resolved or ""))
    rows.sort()
    with open(a.out, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(("created", "outcome", "resolved"))
        w.writerows(rows)
    print(f"flow: {len(rows)} = {on_board} cards on the board + {off_board} cards seen only in a queue "
          f"+ {len(copies) - off_board} queue items, minus what has no date or came after {a.until}")
    print(f"      {dict(Counter(r[1] for r in rows))} undated={dict(undated)}")

    verdicts, refused, ignored = defaultdict(list), set(), set()
    events = []
    for f in sorted(a.telemetry.expanduser().glob("events-*.jsonl")):
        for line in f.read_text(errors="replace").splitlines():
            if '"proof_' in line:
                try:
                    events.append(json.loads(line))
                except ValueError:
                    pass
    for e in sorted((e for e in events if e.get("event") in ("proof_verdict", "proof_block")), key=lambda e: e["ts"]):
        repo, card = e.get("repo") or "", str(e.get("card"))
        if not repo or not a.since <= e["ts"][:10] <= a.until:
            continue
        if card.startswith(a.card_prefix):
            k = card
        elif (repo, card) in ids:
            k = ids[(repo, card)]
        else:
            if repo.startswith(a.repo_prefix):
                ignored.add((repo, card))
            continue
        if e["event"] == "proof_block":
            refused.add(k)
        elif e.get("verdict") in ("proven", "unproven", "needs-human"):
            verdicts[k].append(e["verdict"])
    n = len(verdicts)
    bounced = {k for k, v in verdicts.items() if "unproven" in v}
    last = Counter(v[-1] for v in verdicts.values())
    pct = lambda x: f"{x} ({x}/{n} = {100 * x / n:.0f}%)"
    print(f"proof: {n} = {sum(isinstance(k, str) for k in verdicts)} cards + "
          f"{sum(isinstance(k, tuple) for k in verdicts)} queue items")
    print(f"      bounced at least once {pct(len(bounced))}, of which proven later "
          f"{sum(verdicts[k][-1] == 'proven' for k in bounced)}")
    print(f"      'proven' refused by the hook {pct(len(refused & set(verdicts)))}")
    print(f"      last verdict {dict(last)}")
    print(f"      ids in the ledger that are neither card nor queue item: {len(ignored)}")


if __name__ == "__main__":
    main()
