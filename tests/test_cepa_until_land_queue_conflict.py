#!/usr/bin/env python3
"""`cepa run land --yes` joins a merge conflict that is only in the queue file
(feedback fb-20261208-2, 2026-12-08).

The case: `cepa run decide kairos-etapa-1/2026-12-08-1144` stopped on a CONFLICT
in `.claude/queues/kairos-etapa-1/queue.yaml` and told the owner to resolve it,
`git add`, `git commit` and run the landing again by hand, though only
`cepa-queue` writes that file. The landing now:

  - joins a conflict ONLY in queue files by item id (most advanced state wins,
    the marks of both sides stay), prints what it joined, concludes the merge
    commit and goes on to the build and the push in the same call;
  - on a conflict in any other file, still stops (exit 4, `parou: conflito`,
    the Herdr report as before), but the queue files in it are already joined
    and staged, only the other files are listed, and the output proposes one
    command that adds them, concludes the merge and lands again;
  - on a queue it cannot join (both sides changed the same `why`), stops the
    same way, naming item and field, and loses nothing;
  - when git refuses the merge commit (a hook), stops with exit 4 showing git's
    reason and the command that resumes, never `--no-verify`;
  - commits first the queue marks the clone holds uncommitted when the run
    branch changed the same queue file (git would refuse the merge outright),
    and takes the return point after that commit.

Every case runs a real `cepa-until` night against a fake repo, changes the queue
on both sides, then runs the real `land --yes`.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import (  # noqa: E402
    CEPA_UNTIL, FAILURES, check, item, build_repo)
from test_cepa_until_land import night, land, commit, with_origin, state  # noqa: E402
from test_cepa_until_land_herdr import (  # noqa: E402
    land_on_hc_terminal, check_needs_you, events, last)
from test_cepa_until_run_branch import git, plan_of  # noqa: E402

PLAN = ".claude/programs/fila/plan.yaml"


def load(path):
    return yaml.safe_load(Path(path).read_text())


def edit_queue(tree, change, message="fila na branch"):
    """Edits the queue in `tree` (the run worktree) and commits it there."""
    path = Path(tree) / PLAN
    data = load(path)
    change(data)
    path.write_text(yaml.safe_dump(data, allow_unicode=True))
    git(tree, "add", PLAN)
    git(tree, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", message)
    return git(tree, "rev-parse", "HEAD")


def accept_branch_tip(root, run_id, sha):
    """The run's proposal records the branch tip; moving the branch after the
    run would be refused, so the state is moved with it."""
    path = next((Path(root) / ".claude/programs/fila/until").glob(f"{run_id}.estado.json"))
    st = json.loads(path.read_text())
    for action in st.get("acoes") or []:
        if action.get("id") == "aterrissar":
            action["sha"] = sha
    path.write_text(json.dumps(st))


def by_id(root):
    return {i["id"]: i for i in load(Path(root) / PLAN)["items"]}


def the_branch_marks_the_queue(root, run_id, tree):
    """The run branch also touched the queue: a1 got a note on the same line the
    clone's run marked (a conflict), a2 was marked blocked, a3 is new."""
    def change(data):
        for i in data["items"]:
            if i["id"] == "a1":
                i["evidence"] = "nota da branch"
            if i["id"] == "a2":
                i["status"] = "blocked"
        data["items"].append({"id": "a3", "title": "item a3", "why": "porque",
                              "status": "pending", "blocked_by": [],
                              "human_pending": None, "evidence": None})
    accept_branch_tip(root, run_id, edit_queue(tree, change))


def repo_with_night():
    tmp = tempfile.TemporaryDirectory()
    root = build_repo(tmp.name, [item("a1"), item("a2")])
    remote = with_origin(root)
    run_id, branch, tree = night(root)
    return tmp, root, remote, run_id, branch, tree


def remote_head(remote):
    return subprocess.run(["git", "--git-dir", str(remote), "rev-parse", "HEAD"],
                          capture_output=True, text=True).stdout.strip()


def unmerged(root):
    return git(root, "diff", "--name-only", "--diff-filter=U").split()


def test_a_conflict_only_in_the_queue_is_joined_and_the_landing_goes_on():
    tmp, root, remote, run_id, branch, tree = repo_with_night()
    with tmp:
        the_branch_marks_the_queue(root, run_id, tree)
        before = git(root, "rev-parse", "HEAD")
        p = land(root, run_id, "--yes")
        out = p.stdout + p.stderr
        check("o pouso sai 0 sem intervenção", p.returncode == 0, out)
        check("o estado vira aterrissado", state(root).get("estado") == "aterrissado",
              str(state(root)))
        items = by_id(root)
        check("a1: done do clone, com a evidência do clone e a nota da branch",
              items["a1"]["status"] == "done" and "ok" in items["a1"]["evidence"]
              and "nota da branch" in items["a1"]["evidence"], str(items["a1"]))
        check("a2: done do clone vence o blocked da branch",
              items["a2"]["status"] == "done", str(items["a2"]))
        check("a3: o item novo da branch entrou", "a3" in items, str(list(items)))
        check("a ordem tem o item novo no fim", list(items) == ["a1", "a2", "a3"])
        check("a saída diz que juntou a fila e o que juntou",
              "joined by the landing" in out and "a1" in out and "a3" in out, out)
        merge_line = next((l for l in out.splitlines() if "[1/3] merge" in l), "")
        check("a linha do passo merge diz que a fila foi juntada pelo pouso",
              "done:" in merge_line and "queue conflict joined by the landing" in merge_line,
              merge_line or out)
        check("o merge foi concluído pelo próprio pouso, com dois pais",
              len(git(root, "rev-list", "--parents", "-1", "HEAD").split()) == 3
              and git(root, "rev-parse", "HEAD^1") == before)
        check("o commit do merge é o do git (mensagem de merge)",
              git(root, "log", "-1", "--format=%s").startswith("Merge branch"),
              git(root, "log", "-1", "--format=%s"))
        check("o build rodou e o push levou o merge ao origin",
              "green" in out and remote_head(remote) == git(root, "rev-parse", "HEAD"),
              out)
        check("a branch e a worktree da noite saíram",
              not git(root, "branch", "--list", branch) and not Path(tree).exists())
        check("nenhum arquivo ficou em conflito", unmerged(root) == [])


def test_a_conflict_in_the_queue_and_another_file_stops_with_a_resume_command():
    tmp, root, remote, run_id, branch, tree = repo_with_night()
    with tmp:
        the_branch_marks_the_queue(root, run_id, tree)
        commit(root, "a1.txt", "outro conteudo", "main mexeu no a1.txt")
        before = git(root, "rev-parse", "HEAD")
        p = land(root, run_id, "--yes")
        out = p.stdout + p.stderr
        check("sai 4, como o conflito de hoje", p.returncode == 4, out)
        check("o estado fica parado em conflito",
              (state(root).get("aterrissagem") or {}).get("parou") == "conflito"
              and state(root).get("estado") == "esperando-dono", str(state(root)))
        check("só o outro arquivo segue em conflito", unmerged(root) == ["a1.txt"],
              str(unmerged(root)))
        listed = out.split("CONFLICT", 1)[1].split("fix the files", 1)[0]
        check("a lista de arquivos traz o a1.txt e não a fila",
              "a1.txt" in listed and "plan.yaml" not in listed.split("joined")[0],
              listed)
        check("a fila já está juntada e no índice",
              PLAN in git(root, "diff", "--cached", "--name-only").split()
              and "<<<<<<<" not in (root / PLAN).read_text(), out)
        check("a saída diz o que juntou na fila", "a3" in out and "a1" in out, out)
        quoted_root = str(root.resolve())  # the landing prints the resolved path
        command = (f"git -C {quoted_root} add a1.txt && git -C {quoted_root} commit "
                   f"--no-edit && cepa run land fila/{run_id} --repo {quoted_root} --yes")
        check("propõe o comando que adiciona, conclui e retoma, exatamente",
              command in [l.strip() for l in out.splitlines()], out[-700:])
        check("o HEAD não andou", git(root, "rev-parse", "HEAD") == before)
        check("sem segundo comando: não tenta commitar no meio do merge",
              "to commit by hand" not in out and "commit: not made" not in out, out)

        # The owner fixes a1.txt and pastes the command (with `cepa` shimmed).
        (root / "a1.txt").write_text("resolvido")
        shim = Path(tmp.name) / "shim"
        shim.mkdir()
        (shim / "cepa").write_text(
            f"#!/bin/sh\nshift\nexec {sys.executable} {CEPA_UNTIL} \"$@\"\n")
        (shim / "cepa").chmod(0o755)
        env = dict(os.environ, PATH=f"{shim}:{os.environ['PATH']}",
                   CEPA_WORKTREE_HOME=str(root.parent / "worktrees"),
                   GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        elsewhere = Path(tmp.name) / "outra-pasta"
        elsewhere.mkdir()
        r = subprocess.run(["sh", "-c", command], cwd=elsewhere, env=env,
                           capture_output=True, text=True, timeout=180)
        check("o comando proposto conclui o merge e retoma até aterrissar",
              r.returncode == 0 and state(root).get("estado") == "aterrissado",
              r.stdout + r.stderr)
        check("...sem refazer o merge: já feito, retomando do build",
              "already done" in r.stdout, r.stdout)
        check("...e o merge leva as marcas dos dois lados",
              "nota da branch" in by_id(root)["a1"]["evidence"]
              and "a3" in by_id(root), str(by_id(root)))
        check("...e o push levou ao origin",
              remote_head(remote) == git(root, "rev-parse", "HEAD"))
        check("...e as marcas da fila e os registros da corrida foram commitados",
              "queue marks and run records" in git(root, "log", "--format=%s", "-5")
              and not git(root, "status", "--porcelain", "--", ".claude/queues"),
              git(root, "log", "--format=%s", "-5") + git(root, "status", "--porcelain"))


def test_an_undecidable_queue_stops_naming_item_and_field_and_loses_nothing():
    tmp, root, remote, run_id, branch, tree = repo_with_night()
    with tmp:
        # both sides changed the `why` of a1: no side can be chosen
        def change(data):
            for i in data["items"]:
                if i["id"] == "a1":
                    i["why"] = "porque da branch"
        accept_branch_tip(root, run_id, edit_queue(tree, change))
        data = load(root / PLAN)
        data["items"][0]["why"] = "porque do clone"
        (root / PLAN).write_text(yaml.safe_dump(data, allow_unicode=True))
        git(root, "add", PLAN)
        git(root, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm",
            "fila no clone")
        before = git(root, "rev-parse", "HEAD")
        p = land(root, run_id, "--yes")
        out = p.stdout + p.stderr
        check("sai 4", p.returncode == 4, out)
        check("o motivo nomeia o item e o campo", "a1" in out and "`why`" in out, out)
        text = (root / PLAN).read_text()
        check("nada se perdeu: os dois porques seguem no arquivo em conflito",
              "porque do clone" in text and "porque da branch" in text
              and PLAN in unmerged(root), text[:400])
        check("a branch e o HEAD seguem onde estavam",
              git(root, "rev-parse", "HEAD") == before
              and git(root, "branch", "--list", branch), out)
        check("propõe o comando com a fila entre os arquivos a corrigir",
              f"add {PLAN} && git -C" in out and f"cepa run land fila/{run_id} --repo" in out, out)
        check("o estado diz conflito", (state(root).get("aterrissagem") or {})
              .get("parou") == "conflito")


def test_a_hook_that_refuses_the_concluding_commit_stops_with_exit_4():
    tmp, root, remote, run_id, branch, tree = repo_with_night()
    with tmp:
        the_branch_marks_the_queue(root, run_id, tree)
        hook = root / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!/bin/sh\n[ -f .git/MERGE_HEAD ] && "
                        "{ echo recusado-pelo-hook >&2; exit 1; }\nexit 0\n")
        hook.chmod(0o755)
        p = land(root, run_id, "--yes")
        out = p.stdout + p.stderr
        check("sai 4", p.returncode == 4, out)
        check("mostra a razão do git", "recusado-pelo-hook" in out, out)
        check("sem segundo comando: não tenta commitar no meio do merge",
              "to commit by hand" not in out and "commit: not made" not in out, out)
        check("o merge segue aberto, com a fila juntada e no índice",
              (root / ".git" / "MERGE_HEAD").exists() and unmerged(root) == []
              and PLAN in git(root, "diff", "--cached", "--name-only").split(), out)
        check("propõe só concluir e retomar, sem add",
              f"git -C {root.resolve()} commit --no-edit && cepa run land "
              f"fila/{run_id} --repo {root.resolve()} --yes"
              in [l.strip() for l in out.splitlines()]
              and " add " not in out.split("then run this")[-1], out)
        check("nunca contorna o hook: o estado é conflito e o HEAD não andou",
              (state(root).get("aterrissagem") or {}).get("parou") == "conflito")
        hook.unlink()
        git(root, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "--no-edit")
        p = land(root, run_id, "--yes")
        check("depois de o dono concluir, rodar de novo retoma e aterrissa",
              p.returncode == 0 and state(root).get("estado") == "aterrissado",
              p.stdout + p.stderr)
        check("...e as marcas da fila e os registros da corrida foram commitados",
              "queue marks and run records" in git(root, "log", "--format=%s", "-5")
              and not git(root, "status", "--porcelain", "--", ".claude/queues"),
              git(root, "log", "--format=%s", "-5") + git(root, "status", "--porcelain"))


def test_uncommitted_queue_marks_are_committed_first_when_the_branch_touched_the_queue():
    tmp, root, remote, run_id, branch, tree = repo_with_night()
    with tmp:
        the_branch_marks_the_queue(root, run_id, tree)
        # the clone holds an owner/run mark in the queue that is not committed yet
        data = load(root / PLAN)
        for i in data["items"]:
            if i["id"] == "a2":
                i["evidence"] = "marca do clone sem commit"
        (root / PLAN).write_text(yaml.safe_dump(data, allow_unicode=True))
        check("(preparo) a fila do clone está suja", PLAN in git(root, "status", "--porcelain"))
        committed_before = git(root, "rev-parse", "HEAD")
        p = land(root, run_id, "--yes")
        out = p.stdout + p.stderr
        check("o pouso sai 0 em vez de o git recusar o merge", p.returncode == 0, out)
        check("a saída diz que commitou as marcas antes do merge",
              "queue marks committed before the merge" in out, out)
        marks = git(root, "log", "--format=%H %s", "--grep",
                    "queue marks before the merge").splitlines()
        check("existe o commit das marcas, com a mensagem do pouso", len(marks) == 1
              and f"until fila/{run_id} land" in marks[0], str(marks))
        return_point = (state(root).get("aterrissagem") or {}).get("retorno")
        check("a saída diz que o ponto de retorno andou, para depois desse commit",
              f"return point is now {marks[0].split()[0][:10]}, after that commit" in out,
              out)
        check("o ponto de retorno é DEPOIS desse commit",
              return_point == marks[0].split()[0] and return_point != committed_before,
              f"{return_point} {marks}")
        check("...e nele a marca do clone está (o reset --keep não a perde)",
              "marca do clone sem commit" in git(root, "show", f"{return_point}:{PLAN}"))
        check("a marca do clone chegou à fila final, junto com a da branch",
              "marca do clone sem commit" in str(by_id(root)["a2"]["evidence"])
              and "nota da branch" in by_id(root)["a1"]["evidence"], str(by_id(root)))
        check("o clone termina limpo", git(root, "status", "--porcelain",
                                           "--untracked-files=no") == "")


def test_a_dirty_queue_the_branch_did_not_touch_behaves_as_before():
    tmp, root, remote, run_id, branch, tree = repo_with_night()
    with tmp:
        data = load(root / PLAN)
        data["items"][1]["evidence"] = "marca do clone sem commit"
        (root / PLAN).write_text(yaml.safe_dump(data, allow_unicode=True))
        p = land(root, run_id, "--yes")
        out = p.stdout + p.stderr
        check("o pouso sai 0", p.returncode == 0, out)
        check("nada é commitado antes do merge",
              "queue marks committed before the merge" not in out
              and not git(root, "log", "--format=%s", "--grep",
                          "queue marks before the merge"), out)
        check("a marca suja sobrevive ao merge",
              "marca do clone sem commit" in str(by_id(root)["a2"]["evidence"]))


def test_herdr_report_for_the_stopped_landing_is_unchanged_and_a_joined_one_is_not_stopped():
    tmp, root, remote, run_id, branch, tree = repo_with_night()
    with tmp:
        the_branch_marks_the_queue(root, run_id, tree)
        commit(root, "a1.txt", "outro conteudo", "main mexeu no a1.txt")
        code, out = land_on_hc_terminal(root, run_id)
        check_needs_you("(queue + outro arquivo)", code, out, 4,
                        "fila: landing stopped, merge conflict")
    tmp, root, remote, run_id, branch, tree = repo_with_night()
    with tmp:
        the_branch_marks_the_queue(root, run_id, tree)
        code, out = land_on_hc_terminal(root, run_id)
        check("só a fila: sai 0 e não diz 'landing stopped'",
              code == 0 and "landing stopped" not in out, out[-400:])
        check("...e o último título é o de pouso concluído",
              last(events(out), "title") == "fila: landed", str(events(out))[-300:])


def land_with_env(root, run_id, **extra):
    env = dict(os.environ)
    env.setdefault("CEPA_WORKTREE_HOME", str(root.parent / "worktrees"))
    env.update(extra)
    return subprocess.run(
        [sys.executable, str(CEPA_UNTIL), "aterrissar", f"fila/{run_id}",
         "--repo", str(root), "--yes"],
        capture_output=True, text=True, cwd=str(root), env=env, timeout=120)


def broken_resolver(base_dir, how):
    """A PYTHONPATH with a `sitecustomize` that makes ONLY `cepa-queue
    resolve-conflict` misbehave: crash, print text that is not JSON, or print
    JSON that is not a report. Everything else in the landing runs as it is."""
    d = Path(base_dir) / f"broken-resolver-{how}"
    d.mkdir()
    action = {"crash": "sys.stderr.write('Traceback (most recent call last):\\nRuntimeError: "
                       "the resolver crashed\\n'); sys.stderr.flush(); os._exit(1)",
              "text": "print('this is not json'); sys.stdout.flush(); os._exit(0)",
              "list": "print('[]'); sys.stdout.flush(); os._exit(0)",
              "list1": "print('[1]'); sys.stdout.flush(); os._exit(0)"}[how]
    (d / "sitecustomize.py").write_text(
        "import os, sys\n"
        "argv = getattr(sys, 'orig_argv', [])\n"
        "if any(a.endswith('cepa-queue') for a in argv) and 'resolve-conflict' in argv:\n"
        f"    {action}\n")
    return str(d)


def test_a_resolver_that_crashes_or_answers_nothing_readable_stops_as_before():
    for how in ("crash", "text", "list", "list1"):
        tmp, root, remote, run_id, branch, tree = repo_with_night()
        with tmp:
            the_branch_marks_the_queue(root, run_id, tree)
            before = git(root, "rev-parse", "HEAD")
            p = land_with_env(root, run_id, PYTHONPATH=broken_resolver(tmp.name, how))
            out = p.stdout + p.stderr
            check(f"({how}) o pouso sai 4, sem traceback do próprio pouso",
                  p.returncode == 4 and "Traceback (most recent call last)" not in
                  out.split("CONFLICT")[0], out)
            check(f"({how}) o estado fica parado em conflito",
                  (state(root).get("aterrissagem") or {}).get("parou") == "conflito"
                  and state(root).get("estado") == "esperando-dono", str(state(root)))
            check(f"({how}) a fila segue em conflito, com os marcadores",
                  unmerged(root) == [PLAN] and "<<<<<<<" in (root / PLAN).read_text())
            listed = out.split("CONFLICT", 1)[-1].split("fix the files", 1)[0]
            check(f"({how}) a lista de arquivos traz a fila", PLAN in listed, out)
            check(f"({how}) não diz que juntou nada",
                  "joined by the landing" not in out, out)
            quoted_root = str(root.resolve())
            command = (f"git -C {quoted_root} add {PLAN} && git -C {quoted_root} commit "
                       f"--no-edit && cepa run land fila/{run_id} --repo {quoted_root} --yes")
            check(f"({how}) propõe o comando que adiciona a fila, conclui e retoma",
                  command in [l.strip() for l in out.splitlines()], out[-600:])
            check(f"({how}) o HEAD não andou", git(root, "rev-parse", "HEAD") == before)


def test_a_refused_concluding_commit_needs_you_on_the_herdr_terminal():
    tmp, root, remote, run_id, branch, tree = repo_with_night()
    with tmp:
        the_branch_marks_the_queue(root, run_id, tree)
        hook = root / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!/bin/sh\n[ -f .git/MERGE_HEAD ] && "
                        "{ echo recusado-pelo-hook >&2; exit 1; }\nexit 0\n")
        hook.chmod(0o755)
        code, out = land_on_hc_terminal(root, run_id)
        check("(hook recusou) o hook recusou mesmo", "recusado-pelo-hook" in out, out[-400:])
        check_needs_you("(hook recusou o commit)", code, out, 4,
                        "fila: landing stopped, merge conflict")


def test_two_sides_that_agree_item_by_item_say_so():
    tmp, root, remote, run_id, branch, tree = repo_with_night()
    with tmp:
        # the branch records exactly what the clone's run marked, formatted another
        # way: git sees a conflict, the join finds nothing to reconcile
        clone_plan = load(root / PLAN)
        check("(preparo) o clone tem marcas da corrida",
              clone_plan["items"][0]["status"] == "done", str(clone_plan["items"][0]))

        def backwards(d):
            return {k: d[k] for k in reversed(list(d))}
        reordered = backwards({**clone_plan, "items": [backwards(i) for i in
                                                       clone_plan["items"]]})
        path = Path(tree) / PLAN
        path.write_text(yaml.safe_dump(reordered, allow_unicode=True, sort_keys=False))
        git(tree, "add", PLAN)
        git(tree, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "fila")
        accept_branch_tip(root, run_id, git(tree, "rev-parse", "HEAD"))
        p = land(root, run_id, "--yes")
        out = p.stdout + p.stderr
        check("o pouso sai 0 e aterrissa", p.returncode == 0
              and state(root).get("estado") == "aterrissado", out)
        check("(preparo) houve conflito na fila e o pouso a juntou",
              "conflict only in the queue" in out, out)
        check("a saída diz que os dois lados já concordavam item a item",
              "both sides already agreed item by item" in out, out)
        check("a fila final é a que os dois lados tinham",
              {k: v["status"] for k, v in by_id(root).items()}
              == {i["id"]: i["status"] for i in clone_plan["items"]}, str(by_id(root)))


def test_a_branch_with_no_common_ancestor_commits_nothing_before_the_merge():
    tmp, root, remote, run_id, branch, tree = repo_with_night()
    with tmp:
        def change(data):
            for i in data["items"]:
                if i["id"] == "a1":
                    i["evidence"] = "nota da branch"
        edit_queue(tree, change)
        # the branch tip becomes a root commit of the same tree: it changed the
        # queue and shares no history with the clone
        orphan = git(tree, "-c", "user.email=t@t", "-c", "user.name=t", "commit-tree",
                     "HEAD^{tree}", "-m", "sem ancestral")
        git(tree, "update-ref", f"refs/heads/{branch}", orphan)
        accept_branch_tip(root, run_id, orphan)
        data = load(root / PLAN)
        data["items"][1]["evidence"] = "marca do clone sem commit"
        (root / PLAN).write_text(yaml.safe_dump(data, allow_unicode=True))
        check("(preparo) a fila do clone está suja e a branch não tem ancestral comum",
              PLAN in git(root, "status", "--porcelain")
              and subprocess.run(["git", "merge-base", "HEAD", branch], cwd=root,
                                 capture_output=True).returncode != 0)
        p = land(root, run_id, "--yes")
        out = p.stdout + p.stderr
        check("o pouso para: o git recusa histórias sem ancestral", p.returncode != 0
              and "unrelated histories" in out, out)
        check("nada é commitado antes do merge",
              "queue marks committed before the merge" not in out
              and not git(root, "log", "--format=%s", "--grep", "queue marks before the merge"),
              out)
        check("a marca do clone não se perdeu",
              "marca do clone sem commit" in (root / PLAN).read_text())


def main():
    print("cepa run land: conflito no queue.yaml\n")
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"{name}:")
            fn()
    print()
    if FAILURES:
        print(f"✗ {len(FAILURES)} falha(s): {', '.join(FAILURES)}")
        return 1
    print("✓ tudo verde")
    return 0


if __name__ == "__main__":
    sys.exit(main())
