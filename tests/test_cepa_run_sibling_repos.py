#!/usr/bin/env python3
"""cepa-run — the full build when the queue's code lives in sibling repos.

Runs `wego-documentos/2026-12-11-2229` and `wego-documentos/2026-12-17-0942`
(fb-20261217-4): the queue lives in a product repo with `.claude/no-build`
and the code in sibling clones (`../wego-documentos-backend`, ...). The
supervisor found no build, recorded `verify: null`, and every round left the
full build to it, which ran nothing.

The cases below pin the fix:
  - a `.claude/no-build` repo whose queue names an existing sibling git repo,
    with no declaration, refuses to start and names the sibling and the file
    where its build goes (owner's launch default for verify-em-repos-irmaos:
    refuse, and say on screen which build is missing);
  - `--verify` and `--no-verify` still decide over the refusal;
  - `code-repos.yaml` next to the queue declares the siblings; the build of
    each one is found by its files (or given by `verify:`) and the run starts
    with it in `run_start`, and runs it after each `done` item;
  - a declared sibling with no known build and no `verify:` refuses, naming it.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import (  # noqa: E402
    FAILURES, check, fake_claude, item, ledger_of, build_repo)
from test_cepa_until_run_branch import WORKS, plan_of, _commits  # noqa: E402

CEPA_RUN = Path(__file__).resolve().parents[1] / "common" / "bin" / "cepa-run"


def _run(tmp, root, binv, *extra):
    return subprocess.run(
        [sys.executable, str(CEPA_RUN), "fila", "--repo", str(root),
         "--for", "2h", "--no-analysis", *extra],
        capture_output=True, text=True, timeout=120,
        env=dict(os.environ, PATH=f"{binv}:{os.environ['PATH']}",
                 FAKE_PLANO=str(plan_of(root)), CEPA_RUN_READER="off",
                 FAKE_CHAMADAS=str(Path(tmp) / "chamadas.jsonl"),
                 CEPA_WORKTREE_HOME=str(Path(tmp) / "worktrees"),
                 CEPA_TELEMETRY_DIR=str(Path(tmp) / "telemetria")))


def _sibling(tmp, name, suite_mark=None):
    """A git repo next to `<tmp>/repo`. With `suite_mark`, it has a
    `tests/run-all.sh` that appends to that file."""
    sib = Path(tmp) / name
    sib.mkdir()
    subprocess.run(["git", "init", "-q", "."], cwd=sib, check=True)
    if suite_mark is not None:
        (sib / "tests").mkdir()
        suite = sib / "tests" / "run-all.sh"
        suite.write_text(f"#!/bin/sh\necho {name} >> {suite_mark}\nexit 0\n")
        suite.chmod(0o755)
    else:
        (sib / "README").write_text("x\n")
    _commits(sib, "base")
    return sib


def _product_repo(tmp, mention):
    """The queue repo: `.claude/no-build`, no suite, and an item whose title
    names the sibling repo `mention`."""
    it = item("a1")
    it["title"] = f"tela nova em {mention}"
    root = build_repo(tmp, [it])
    (root / ".claude" / "no-build").write_text("")
    _commits(root, "no-build")
    return root


def _declare(root, entries):
    f = plan_of(root).parent / "code-repos.yaml"
    f.write_text(yaml.safe_dump(entries), encoding="utf-8")
    _commits(root, "code-repos")
    return f


def _starts(root):
    return [e for e in ledger_of(root) if e["evento"] == "run_start"]


def test_undeclared_sibling_refuses_and_names_the_missing_build():
    with tempfile.TemporaryDirectory() as tmp:
        _sibling(tmp, "svc-backend", suite_mark=Path(tmp) / "m")
        root = _product_repo(tmp, "svc-backend")
        p = _run(tmp, root, fake_claude(tmp, WORKS))
        check("fila que cita repo irmão, sem declaração: o run não começa",
              p.returncode == 2 and not _starts(root),
              f"saiu {p.returncode}: {p.stderr[-400:]}")
        check("...e a tela diz qual repo irmão e onde declarar o build",
              "svc-backend" in p.stderr and "code-repos.yaml" in p.stderr,
              p.stderr[-600:])


def test_no_verify_and_verify_still_decide():
    with tempfile.TemporaryDirectory() as tmp:
        _sibling(tmp, "svc-backend")
        root = _product_repo(tmp, "svc-backend")
        p = _run(tmp, root, fake_claude(tmp, WORKS), "--no-verify")
        check("--no-verify passa por cima da recusa",
              p.returncode == 0 and _starts(root)
              and _starts(root)[0].get("verify") is None,
              f"saiu {p.returncode}: {p.stderr[-300:]}")
    with tempfile.TemporaryDirectory() as tmp:
        _sibling(tmp, "svc-backend")
        root = _product_repo(tmp, "svc-backend")
        p = _run(tmp, root, fake_claude(tmp, WORKS), "--verify", "true")
        check("--verify passa por cima da recusa",
              p.returncode == 0 and _starts(root)
              and _starts(root)[0].get("verify") == "true",
              f"saiu {p.returncode}: {p.stderr[-300:]}")


def test_a_name_that_is_not_a_sibling_repo_does_not_refuse():
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "pasta-solta").mkdir()   # exists, but is not a git repo
        root = _product_repo(tmp, "pasta-solta")
        p = _run(tmp, root, fake_claude(tmp, WORKS))
        check("nome de pasta que não é repo git não trava o run",
              p.returncode == 0 and _starts(root)
              and _starts(root)[0].get("verify") is None,
              f"saiu {p.returncode}: {p.stderr[-300:]}")


def test_declared_sibling_build_is_found_and_runs():
    with tempfile.TemporaryDirectory() as tmp:
        mark = Path(tmp) / "build-irmao"
        sib = _sibling(tmp, "svc-backend", suite_mark=mark)
        root = _product_repo(tmp, "svc-backend")
        _declare(root, [{"path": "../svc-backend"}])
        p = _run(tmp, root, fake_claude(tmp, WORKS))
        start = _starts(root)
        verify = (start[0].get("verify") or "") if start else ""
        check("repo irmão declarado: o run começa com o build dele no run_start",
              p.returncode == 0 and str(sib.resolve()) in verify
              and "tests/run-all.sh" in verify,
              f"saiu {p.returncode}: {start} {p.stderr[-300:]}")
        check("...e o build do irmão rodou depois do item done",
              mark.exists() and "svc-backend" in mark.read_text(),
              p.stdout[-400:])


def test_declared_sibling_with_explicit_verify():
    with tempfile.TemporaryDirectory() as tmp:
        mark = Path(tmp) / "build-explicito"
        sib = _sibling(tmp, "svc-backend")
        root = _product_repo(tmp, "svc-backend")
        _declare(root, [{"path": "../svc-backend",
                         "verify": f"pwd >> {mark}"}])
        p = _run(tmp, root, fake_claude(tmp, WORKS))
        check("verify: declarado é o comando usado, dentro do irmão",
              p.returncode == 0 and mark.exists()
              and set(mark.read_text().split()) == {str(sib.resolve())},
              f"saiu {p.returncode}: {p.stderr[-300:]}")


def test_declared_sibling_without_known_build_refuses_naming_it():
    with tempfile.TemporaryDirectory() as tmp:
        _sibling(tmp, "svc-backend")   # no mvnw, gradlew, suite, package.json
        root = _product_repo(tmp, "svc-backend")
        _declare(root, [{"path": "../svc-backend"}])
        p = _run(tmp, root, fake_claude(tmp, WORKS))
        check("irmão declarado sem build conhecido: o run não começa",
              p.returncode == 2 and not _starts(root),
              f"saiu {p.returncode}: {p.stderr[-300:]}")
        check("...e a tela nomeia o irmão e o campo verify:",
              "svc-backend" in p.stderr and "verify:" in p.stderr,
              p.stderr[-600:])


def test_unnamed_sibling_and_substring_name_do_not_refuse():
    # A git repo next door that the queue does not cite is not the queue's
    # code; and `svc-backend-old` does not cite `svc-backend`.
    with tempfile.TemporaryDirectory() as tmp:
        _sibling(tmp, "outro-repo")
        _sibling(tmp, "svc-backend")
        root = _product_repo(tmp, "svc-backend-old")
        p = _run(tmp, root, fake_claude(tmp, WORKS))
        check("repo vizinho não citado (nem por substring) não trava o run",
              p.returncode == 0 and _starts(root)
              and _starts(root)[0].get("verify") is None,
              f"saiu {p.returncode}: {p.stderr[-300:]}")


def test_two_declared_siblings_are_both_built():
    with tempfile.TemporaryDirectory() as tmp:
        mark = Path(tmp) / "builds"
        _sibling(tmp, "svc-a", suite_mark=mark)
        _sibling(tmp, "svc-b", suite_mark=mark)
        root = _product_repo(tmp, "svc-a")
        _declare(root, [{"path": "../svc-a"}, {"path": "../svc-b"}])
        p = _run(tmp, root, fake_claude(tmp, WORKS))
        built = set(mark.read_text().split()) if mark.exists() else set()
        check("dois irmãos declarados: os dois builds rodam",
              p.returncode == 0 and built == {"svc-a", "svc-b"},
              f"saiu {p.returncode}: {built} {p.stderr[-300:]}")
    with tempfile.TemporaryDirectory() as tmp:
        _sibling(tmp, "svc-a")
        _sibling(tmp, "svc-b")
        root = _product_repo(tmp, "svc-a")
        _declare(root, [{"path": "../svc-a", "verify": "true"},
                        {"path": "../svc-b", "verify": "false"}])
        p = _run(tmp, root, fake_claude(tmp, WORKS))
        verdicts = [e for e in ledger_of(root)
                    if e["evento"] in ("verify", "partida_conferida")]
        check("...e o vermelho do segundo irmão conta como build vermelho",
              verdicts and not any(e.get("verde") for e in verdicts),
              f"saiu {p.returncode}: {verdicts}")


def test_declared_path_that_does_not_exist_refuses():
    with tempfile.TemporaryDirectory() as tmp:
        root = _product_repo(tmp, "svc-backend")
        _declare(root, [{"path": "../nao-existe", "verify": "true"}])
        p = _run(tmp, root, fake_claude(tmp, WORKS))
        check("caminho declarado que não existe: o run não começa",
              p.returncode == 2 and not _starts(root)
              and "nao-existe" in p.stderr,
              f"saiu {p.returncode}: {p.stderr[-300:]}")


def main():
    print("cepa-run — build dos repositórios irmãos\n")
    for given_name, fn in sorted(globals().items()):
        if given_name.startswith("test_") and callable(fn):
            print(f"{given_name}:")
            fn()
    print()
    if FAILURES:
        print(f"✗ {len(FAILURES)} falha(s): {', '.join(FAILURES)}")
        return 1
    print("✓ tudo verde")
    return 0


if __name__ == "__main__":
    sys.exit(main())
