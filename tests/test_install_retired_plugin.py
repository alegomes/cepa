#!/usr/bin/env python3
"""A plugin that left the marketplace is uninstalled by a normal install.

`bin/install.sh` derives its plugin list from marketplace.json, so a plugin that
was removed from there stays installed and enabled on a machine that had it.
The installer names the retired ones and uninstalls them.

Hermetic: temp HOME, a fake `claude` first on PATH that keeps the installed set
in installed_plugins.json and fails `uninstall` of what is not there, as the real
one does, and a throwaway copy of the repo. The real installer is never touched.

Run: tests/run-all.sh test_install_retired_plugin
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ENTRY = "maestro@cepa"
REPORT = f"▶ Uninstalled the retired plugin {ENTRY}"
WARNING = f"  ⚠ The retired plugin {ENTRY} is still installed. Remove it with:"
FAILURES = []

FAKE_CLAUDE = """#!%s
import json, os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_CLAUDE_LOG"], "a") as f:
    f.write(" ".join(args) + "\\n")
state = os.path.join(os.environ["HOME"], ".claude", "plugins", "installed_plugins.json")
if args[:2] == ["plugin", "uninstall"]:
    name = args[2]
    scope = args[args.index("--scope") + 1] if "--scope" in args else "user"
    data = json.load(open(state)) if os.path.exists(state) else {"plugins": {}}
    records = data["plugins"].get(name, [])
    # user scope is machine-wide; project and local belong to the folder we are in
    here = [r for r in records if r["scope"] == scope
            and (scope == "user" or os.path.realpath(r["projectPath"]) == os.getcwd())]
    if not here or os.environ.get("FAKE_UNINSTALL_BROKEN"):
        print("error: uninstall failed for " + name, file=sys.stderr)
        sys.exit(1)
    left = [r for r in records if r not in here]
    if left:
        data["plugins"][name] = left
    else:
        del data["plugins"][name]
    json.dump(data, open(state, "w"))
""" % sys.executable


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}   {detail}")
        FAILURES.append(name)


def build_repo(dest):
    mk = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    ign = shutil.ignore_patterns("__pycache__", "node_modules", ".git")
    for f in ["bin", ".claude-plugin"] + [p["source"][2:] for p in mk["plugins"]]:
        shutil.copytree(REPO / f, dest / f, ignore=ign, symlinks=True)


def world(tmp, installed):
    """`installed`: plugin name, or (name, records) for scopes other than user."""
    home, repo, host, fakebin = (tmp / n for n in ("home", "repo", "host", "fakebin"))
    for d in (home / ".claude" / "plugins", host, fakebin):
        d.mkdir(parents=True)
    repo.mkdir()
    build_repo(repo)
    (fakebin / "claude").write_text(FAKE_CLAUDE, encoding="utf-8")
    (fakebin / "claude").chmod(0o755)
    state = home / ".claude" / "plugins" / "installed_plugins.json"
    records = dict(p if isinstance(p, tuple) else (p, [{"scope": "user"}]) for p in installed)
    state.write_text(json.dumps({"plugins": records}), encoding="utf-8")
    env = dict(os.environ, HOME=str(home), FAKE_CLAUDE_LOG=str(tmp / "claude.log"),
               PATH=f"{fakebin}:{os.environ['PATH']}")

    def install(*flags, **extra):
        log = tmp / "claude.log"
        log.write_text("")
        r = subprocess.run(["sh", str(repo / "bin" / "install.sh"), *flags, str(host)],
                           capture_output=True, text=True, env=dict(env, **extra),
                           cwd=str(tmp))
        return r, log.read_text().splitlines()

    def entries():
        return sorted(json.loads(state.read_text(encoding="utf-8"))["plugins"])

    def follow(r):
        """Runs, as printed, each command the warning suggests."""
        lines = r.stdout.splitlines()
        advice = []
        for line in lines[lines.index(WARNING) + 1:] if WARNING in lines else []:
            if not line.startswith("    "):
                break
            advice.append(line.strip())
        codes = [subprocess.run(["sh", "-c", c], env=env, cwd=str(tmp),
                                capture_output=True).returncode for c in advice]
        return advice, codes

    return install, entries, follow


def mentions(r):
    return [line for line in (r.stdout + r.stderr).splitlines() if ENTRY in line]


def test_installed_then_gone():
    for flags in ((), ("--clean",)):
        label = " ".join(flags) or "plain"
        with tempfile.TemporaryDirectory() as d:
            install, entries, _ = world(Path(d).resolve(), [ENTRY, "other@elsewhere"])
            r, calls = install(*flags)
            check(f"{label}: install exits 0", r.returncode == 0, r.stdout[-400:] + r.stderr[-400:])
            check(f"{label}: the retired plugin is uninstalled, nothing else",
                  entries() == ["other@elsewhere"], entries())
            check(f"{label}: and it is reported, once", mentions(r) == [REPORT], mentions(r))
            un = f"plugin uninstall {ENTRY}"
            check(f"{label}: uninstalled before the marketplace is re-registered",
                  un in calls and calls.index(un) < calls.index("plugin marketplace remove cepa"),
                  calls[:5])
            check(f"{label}: never installed again",
                  f"plugin install {ENTRY}" not in calls, calls)

            r, calls = install(*flags)
            check(f"{label}: a second run exits 0 and says nothing about it",
                  r.returncode == 0 and mentions(r) == [], mentions(r))


def test_never_had_it():
    with tempfile.TemporaryDirectory() as d:
        install, entries, _ = world(Path(d).resolve(), [])
        r, _ = install()
        check("absent: exits 0 and is silent", r.returncode == 0 and mentions(r) == [],
              r.stderr[-400:] + str(mentions(r)))


def test_uninstall_fails():
    with tempfile.TemporaryDirectory() as d:
        install, entries, follow = world(Path(d).resolve(), [ENTRY])
        r, calls = install(FAKE_UNINSTALL_BROKEN="1")
        check("broken uninstall: the install still finishes",
              r.returncode == 0 and "plugin install common@cepa" in calls, r.stderr[-400:])
        check("broken uninstall: it says the plugin is still there and how to remove it",
              mentions(r) == [WARNING, f"    claude plugin uninstall {ENTRY}"], mentions(r))


def test_other_scopes():
    """A copy installed for one project is not reached by a plain uninstall:
    the command the warning suggests has to work as printed."""
    for scopes in (("project",), ("local",), ("user", "project", "local")):
        label = "+".join(scopes)
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d).resolve()
            records, projects = [], []
            for scope in scopes:
                record = {"scope": scope}
                if scope != "user":
                    project = tmp / f"project {scope}"   # a space: the path is quoted
                    project.mkdir()
                    projects.append((scope, project))
                    record["projectPath"] = str(project)
                records.append(record)
            install, entries, follow = world(tmp, [(ENTRY, records)])
            r, _ = install()
            check(f"{label}: install exits 0", r.returncode == 0, r.stderr[-400:])
            check(f"{label}: it reports the uninstall only if a user copy was there",
                  (REPORT in r.stdout) == ("user" in scopes), mentions(r))
            check(f"{label}: it warns about what is left", WARNING in r.stdout, mentions(r))
            advice, codes = follow(r)
            expected = [f"(cd '{project}' && claude plugin uninstall {ENTRY} --scope {scope})"
                        for scope, project in projects]
            check(f"{label}: one command per project copy, with its scope and folder",
                  advice == expected, advice)
            check(f"{label}: the suggested commands work and leave nothing installed",
                  codes == [0] * len(expected) and entries() == [], f"{codes} {entries()}")


def test_unreadable_record():
    """A state file the report cannot make sense of never aborts the install."""
    for label, records, content in (("record is a string", ["garbage"], None),
                                    ("corrupted file", [], "{not json")):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d).resolve()
            install, _, _ = world(tmp, [(ENTRY, records)])
            if content is not None:
                (tmp / "home" / ".claude" / "plugins" / "installed_plugins.json").write_text(
                    content, encoding="utf-8")
            r, calls = install()
            check(f"{label}: the install still finishes",
                  r.returncode == 0 and "plugin install common@cepa" in calls,
                  f"{r.returncode} {r.stderr[-400:]}")
            check(f"{label}: and says nothing about the retired plugin",
                  mentions(r) == [], mentions(r))


def main():
    test_installed_then_gone()
    test_other_scopes()
    test_never_had_it()
    test_uninstall_fails()
    test_unreadable_record()
    if FAILURES:
        print(f"\n{len(FAILURES)} failure(s): {', '.join(FAILURES)}")
        sys.exit(1)
    print("\nall green")


if __name__ == "__main__":
    main()
