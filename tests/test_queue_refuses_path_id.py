#!/usr/bin/env python3
"""`cepa-queue add` and `start` refuse an item id with `/`, `\\` or `..`.

Run with `tests/run-all.sh queue_refuses_path_id`. Surface: the CLI
`common/bin/cepa-queue`, called as a subprocess.

The per-item files (docs/validation, docs/proof, docs/pair-review,
.claude/acceptance) are named by id, so such an id points outside them.
`finish --status done` already refused it; now the entry doors do too.

  - add: exit 2, nothing written, an archived target queue stays archived;
  - start (ids that entered through `write` or a hand edit): exit 5, nothing
    written, one line naming the way out (new simple id, this one `dropped` in
    the queue file);
  - ids with a single dot keep working in both.
"""

import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_queue_add_id_of_other_queue import (  # noqa: E402
    FAILURES, add, archived, check, git_repo, ids_of, live, put, refused, run)

# one case per clause of the predicate: `/` (two shapes), `\`, `..`
BAD_IDS = (("sobe", "../evil"), ("barra", "a/b"),
           ("contrabarra", "a\\b"), ("pontos", "a..b"))
GOOD_IDS = ("v1.2", "plain-1")


def start(d, ident):
    return run(d, "start", "fila", ident, "--repo", ".")


def item_of(path, ident):
    return next(i for i in yaml.safe_load(path.read_text())["items"]
                if i["id"] == ident)


def commit_all(d):
    subprocess.run(["git", "-C", str(d), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(d), "-c", "user.email=t@t", "-c",
                    "user.name=t", "commit", "-q", "-m", "filas"], check=True)


def test_add_refuses(base):
    for label, ident in BAD_IDS:
        d = git_repo(base, f"add-{label}")
        target = put(live(d, "fila"), ["a1"])
        before = target.read_text()
        refused(f"add {ident}", d, add(d, "fila", ident), target, before,
                f"'{ident}'", "separador de caminho", "id simples")


def test_add_keeps_archived_queue(base):
    for label, ident in BAD_IDS:
        d = git_repo(base, f"arq-{label}")
        target = put(archived(d, "fila"), ["a1"])
        commit_all(d)
        before = target.read_text()
        r = add(d, "fila", ident)
        check(f"add {ident} em fila arquivada: exit 2, arquivo igual",
              r.returncode == 2 and target.exists()
              and target.read_text() == before, (r.returncode, r.stderr))
        check(f"add {ident} em fila arquivada: não foi restaurada",
              not live(d, "fila").parent.exists())


def test_start_refuses_and_way_out_works(base):
    for label, ident in BAD_IDS:
        d = git_repo(base, f"start-{label}")
        target = put(live(d, "fila"), [ident, "a1"])
        before = target.read_text()
        r = start(d, ident)
        check(f"start {ident}: exit 5", r.returncode == 5,
              (r.returncode, r.stdout, r.stderr))
        check(f"start {ident}: fila byte a byte igual",
              target.read_text() == before)
        lines = r.stderr.strip().splitlines()
        check(f"start {ident}: uma linha com id, causa e saída",
              len(lines) == 1 and all(w in lines[0] for w in (
                  f"'{ident}'", "separador de caminho", "cepa queue add",
                  "id simples")) and lines[0].endswith("nada foi gravado"),
              r.stderr)
        # the way out it names: the file to edit, and the edit leaves it valid
        check(f"start {ident}: nomeia o arquivo e o status a gravar",
              "`dropped`" in r.stderr and str(target.resolve()) in r.stderr,
              r.stderr)
        body = yaml.safe_load(before)
        body["items"][0]["status"] = "dropped"
        target.write_text(yaml.dump(body, allow_unicode=True, sort_keys=False),
                          encoding="utf-8")
        r = run(d, "validate", "fila", "--repo", ".")
        check(f"start {ident}: a fila editada é válida", r.returncode == 0,
              (r.returncode, r.stdout, r.stderr))


def test_start_unknown_id_stays_exit_2(base):
    d = git_repo(base, "start-desconhecido")
    put(live(d, "fila"), ["a1"])
    r = start(d, "../nada")
    check("start de id que a fila não tem: exit 2",
          r.returncode == 2 and "não tem item" in r.stderr, (r.returncode, r.stderr))


def test_normal_ids(base):
    d = git_repo(base, "normais")
    target = put(live(d, "fila"), ["a1"])
    for ident in GOOD_IDS:
        r = add(d, "fila", ident)
        check(f"add {ident}: entra", r.returncode == 0 and ident in ids_of(target),
              (r.returncode, r.stderr))
        r = start(d, ident)
        check(f"start {ident}: reserva",
              r.returncode == 0 and item_of(target, ident)["status"] == "in_progress",
              (r.returncode, r.stderr))


def main():
    with tempfile.TemporaryDirectory() as base:
        test_add_refuses(base)
        test_add_keeps_archived_queue(base)
        test_start_refuses_and_way_out_works(base)
        test_start_unknown_id_stays_exit_2(base)
        test_normal_ids(base)
    if FAILURES:
        print(f"\n✗ {len(FAILURES)} falha(s)")
        sys.exit(1)
    print("\n✓ tudo verde")


if __name__ == "__main__":
    main()
