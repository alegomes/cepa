#!/usr/bin/env python3
"""`tests/run-all.sh --real-claude` and the marker `# real-claude check`.

Why (BACKLOG "O teste da sessão de fechamento com `claude` de verdade falha de
vez em quando dentro do build completo"): the test that opens a real `claude`
wobbled inside every full build, and a red there costs a 65-minute build. A file
that carries the marker line `# real-claude check` never runs in the full suite,
in `--quick` or through a name filter; it runs only with
`tests/run-all.sh --real-claude [terms]`. Each time the runner leaves one out of
what it would have selected, it prints one line naming the file and the command
(not the `  - tests/x.py` shape that cepa-run reads under `com falha:`).

Each case copies the runner into a scratch repo with fake `test_*.py` files and
a fake `claude` first on the PATH that records its calls. Run with
`python3 tests/test_run_all_real_claude.py`.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REAL = "# real-claude" + " check"     # never a line start in THIS file
QUICK = "# repo-wide" + " check"
REAL_FILE = "test_run_close_session_real_claude.py"

failures = 0


def check(name, cond, detail=""):
    global failures
    if cond:
        print(f"ok   {name}")
    else:
        failures += 1
        print(f"FAIL {name}")
        if detail:
            print(detail)


PASS = "import sys\nsys.exit(0)\n"
# What a marked file does when it runs: leaves a trace, and says which skip
# variable it saw (the runner must have removed it in --real-claude).
TRACE = ("import os, sys\n"
         "open('ran-' + os.path.basename(__file__), 'w').write(\n"
         "    os.environ.get('CEPA_SKIP_REAL_CLAUDE', '<unset>'))\n"
         "sys.exit(0)\n")
# The runner copy keeps the real limiter under another name, and the one it
# runs records its first argument (the per-file ceiling) before handing over.
LIMITER_SPY = ("import os, sys\n"
               "from pathlib import Path\n"
               "with open('ceilings.txt', 'a') as f:\n"
               "    f.write(sys.argv[1] + '\\n')\n"
               "real = Path(__file__).with_name('_limiter_real.py')\n"
               "os.execv(sys.executable, [sys.executable, str(real)]"
               " + sys.argv[1:])\n")


def scratch(files):
    """A repo with the runner and `files` ({name: body}) under tests/, and a
    `bin/` with a fake `claude` that records each call in `claude-calls.txt`."""
    d = Path(tempfile.mkdtemp(prefix="runall-real-"))
    (d / "tests").mkdir()
    shutil.copy(ROOT / "tests" / "run-all.sh", d / "tests" / "run-all.sh")
    shutil.copy(ROOT / "tests" / "_run_with_timeout.py",
                d / "tests" / "_limiter_real.py")
    (d / "tests" / "_run_with_timeout.py").write_text(LIMITER_SPY,
                                                      encoding="utf-8")
    for n, body in files.items():
        (d / "tests" / n).write_text(body, encoding="utf-8")
    (d / "bin").mkdir()
    stub = d / "bin" / "claude"
    stub.write_text(f"#!/bin/sh\necho \"$@\" >> '{d}/claude-calls.txt'\nexit 0\n",
                    encoding="utf-8")
    stub.chmod(0o755)
    return d


def run(d, *args, env=None, path=None, shell=None):
    e = {k: v for k, v in os.environ.items() if k not in ("COLUMNS", "LINES")}
    e["PYTHON"] = sys.executable
    e["PATH"] = path if path is not None else f"{d / 'bin'}:{e['PATH']}"
    e.update(env or {})
    sh = shell or ("/bin/bash" if Path("/bin/bash").exists() else "bash")
    r = subprocess.run([sh, str(d / "tests" / "run-all.sh"), *args],
                       cwd=d, env=e, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def ran(d, name):
    return (d / f"ran-{name}").exists()


def notice_lines(out):
    return [l for l in out.splitlines() if l.startswith("fora desta rodada")]


def cepa_run_shape(out):
    """The lines cepa-run would read as failed files."""
    return [l for l in out.splitlines() if re.match(r"^  - (tests/\S+)", l)]


def marked(body=TRACE):
    return "#!/usr/bin/env python3\n" + REAL + "\n" + body


FILES = {"test_real.py": marked(), "test_plain.py": TRACE,
         "test_quicky.py": "#!/usr/bin/env python3\n" + QUICK + "\n" + TRACE}

# ── full suite: the marked file never runs, and the runner says so ──────────
d = scratch(FILES)
rc, out = run(d)
check("suíte completa: roda os outros e sai 0", rc == 0
      and ran(d, "test_plain.py") and ran(d, "test_quicky.py"), out)
check("...o arquivo marcado NÃO roda", not ran(d, "test_real.py")
      and "arquivos rodados: 2 de 2" in out, out)
n = notice_lines(out)
check("...e uma linha avisa o arquivo e o comando que o roda",
      len(n) == 1 and "tests/test_real.py" in n[0]
      and "tests/run-all.sh --real-claude real" in n[0], out)
check("...a linha não tem a forma que o cepa-run lê sob 'com falha:'",
      not cepa_run_shape(out) and "com falha:" not in out, out)
check("...nenhum claude foi chamado", not (d / "claude-calls.txt").exists())
check("...o teto por arquivo continua 900 s",
      (d / "ceilings.txt").read_text().split() == ["900", "900"], out)

# ── --quick: not selected without a term, left out with one ─────────────────
rc, out = run(d, "--quick")
check("--quick sem termos: não roda o marcado e não o cita", rc == 0
      and not ran(d, "test_real.py") and not notice_lines(out), out)
rc, out = run(d, "--quick", "plain")
check("--quick com termo de outro arquivo: sem aviso", rc == 0
      and not notice_lines(out), out)
rc, out = run(d, "--quick", "real")
check("--quick com termo que casa SÓ o marcado: exit 2 apontando o --real-claude",
      rc == 2 and "--real-claude" in out and "tudo verde" not in out
      and not ran(d, "test_real.py"), out)
rc, out = run(d, "--quick", "test_")
check("--quick com termo que casa o marcado e outros: roda os outros e avisa",
      rc == 0 and not ran(d, "test_real.py") and len(notice_lines(out)) == 1, out)

# ── name filter ─────────────────────────────────────────────────────────────
rc, out = run(d, "real")
check("filtro que casa SÓ o marcado: exit 2 apontando o --real-claude",
      rc == 2 and "--real-claude" in out and "tudo verde" not in out
      and not ran(d, "test_real.py"), out)
rc, out = run(d, "plain", "real")
check("...também quando outro termo casa um arquivo comum", rc == 2
      and "--real-claude" in out, out)
rc, out = run(d, "plain")
check("filtro de outro arquivo: roda e não cita o marcado", rc == 0
      and not notice_lines(out) and "arquivos rodados: 1 de 1" in out, out)
rc, out = run(d, "test_")
check("filtro que casa o marcado e outros: não roda o marcado e avisa", rc == 0
      and not ran(d, "test_real.py") and len(notice_lines(out)) == 1, out)
rc, out = run(d, "nada-casa-isto")
check("filtro sem arquivo nenhum segue exit 2", rc == 2
      and "nada-casa-isto" in out, out)
shutil.rmtree(d)

# ── --real-claude ───────────────────────────────────────────────────────────
d = scratch(FILES)
rc, out = run(d, "--real-claude", env={"CEPA_SKIP_REAL_CLAUDE": "1"})
check("--real-claude roda só o marcado", rc == 0 and ran(d, "test_real.py")
      and not ran(d, "test_plain.py") and not ran(d, "test_quicky.py")
      and "arquivos rodados: 1 de 1" in out, out)
check("...e tira CEPA_SKIP_REAL_CLAUDE do ambiente dele",
      (d / "ran-test_real.py").read_text() == "<unset>")
check("...com o teto de 2100 s por arquivo",
      (d / "ceilings.txt").read_text().split() == ["2100"], out)
check("...sem aviso de arquivo de fora", not notice_lines(out), out)
rc, out = run(d, "--real-claude", env={"CEPA_TEST_TIMEOUT": "77"})
check("...e CEPA_TEST_TIMEOUT continua mandando",
      (d / "ceilings.txt").read_text().split() == ["2100", "77"], out)
rc, out = run(d, "--real-claude", "real")
check("--real-claude com termo que casa o marcado roda", rc == 0
      and "arquivos rodados: 1 de 1" in out, out)
rc, out = run(d, "--real-claude", "plain")
check("--real-claude com termo que só casa arquivo comum: exit 2", rc == 2
      and "plain" in out and "tudo verde" not in out, out)
rc, out = run(d, "--real-claude", "real", "nada-casa-isto")
check("...e um termo sem arquivo entre termos válidos também", rc == 2
      and "nada-casa-isto" in out, out)
for args in (("--real-claude", "--quick"), ("--quick", "--real-claude")):
    for f in d.glob("ran-*"):
        f.unlink()
    rc, out = run(d, *args)
    check(f"{' '.join(args)}: exit 2 e a mensagem diz que não se combinam",
          rc == 2 and "não se combinam" in out and not ran(d, "test_real.py"),
          out)
shutil.rmtree(d)

# two marked files: a term picks one, no term runs both
d = scratch({"test_real_um.py": marked(), "test_real_dois.py": marked(),
             "test_plain.py": TRACE})
rc, out = run(d, "--real-claude", "um")
check("--real-claude com termo que casa só um dos dois marcados: roda esse",
      rc == 0 and ran(d, "test_real_um.py") and not ran(d, "test_real_dois.py")
      and not ran(d, "test_plain.py") and "arquivos rodados: 1 de 1" in out, out)
for f in d.glob("ran-*"):
    f.unlink()
rc, out = run(d, "--real-claude")
check("...e sem termos roda os dois", rc == 0 and ran(d, "test_real_um.py")
      and ran(d, "test_real_dois.py") and not ran(d, "test_plain.py")
      and "arquivos rodados: 2 de 2" in out, out)
shutil.rmtree(d)

# the red marked file fails the run, and a timeout is a failure too
d = scratch({"test_real.py": marked("import sys\nprint('FAIL x')\nsys.exit(1)\n")})
rc, out = run(d, "--real-claude")
check("arquivo marcado vermelho derruba o --real-claude", rc == 1
      and "tests/test_real.py" in out, out)
shutil.rmtree(d)

# ── no `claude` on the PATH is exit 2, never a green skip ───────────────────
d = scratch(FILES)
tools = d / "tools"
tools.mkdir()
for tool in ("dirname", "grep", "date", "sort", "head", "tail", "sed", "cat",
             "env", "sh"):
    p = shutil.which(tool)
    if p:
        (tools / tool).symlink_to(p)
rc, out = run(d, "--real-claude", path=str(tools))
check("--real-claude sem `claude` no PATH: exit 2, não verde", rc == 2
      and "claude" in out and "tudo verde" not in out
      and not ran(d, "test_real.py"), out)
shutil.rmtree(d)

# ── no marked file ──────────────────────────────────────────────────────────
d = scratch({"test_plain.py": PASS})
rc, out = run(d, "--real-claude")
check("--real-claude sem arquivo marcado: exit 2, não verde", rc == 2
      and "tudo verde" not in out and REAL in out, out)
rc, out = run(d)
check("suíte completa sem arquivo marcado: igual a antes (bash 3.2 incluso)",
      rc == 0 and not notice_lines(out) and "tudo verde" in out, out)
rc, out = run(d, "--quick", "plain")
check("...e --quick com termo", rc == 2 and "repo-wide" in out, out)
shutil.rmtree(d)

# ── the REAL file is marked: copy it, never launch a real claude ────────────
# The copy lives in a scratch repo without its sibling modules, so even unmarked
# it dies on an import before touching anything; the fake `claude` first on the
# PATH records any call, and the test checks there was none.
real_text = (ROOT / "tests" / REAL_FILE).read_text(encoding="utf-8")
check("o arquivo real tem o marcador no começo de uma linha",
      any(l.startswith(REAL) for l in real_text.splitlines()))
d = scratch({"test_plain.py": TRACE})
shutil.copy(ROOT / "tests" / REAL_FILE, d / "tests" / REAL_FILE)
rc, out = run(d)
check("a suíte completa NÃO executa o teste real de claude (copiado do repo)",
      rc == 0 and REAL_FILE not in "".join(
          l for l in out.splitlines() if not l.startswith("fora desta rodada"))
      and "arquivos rodados: 1 de 1" in out, out)
check("...e avisa dele com o comando", any(
    REAL_FILE in l and "--real-claude" in l for l in notice_lines(out)), out)
check("...nenhum claude foi chamado", not (d / "claude-calls.txt").exists())
# control: without the marker the same copy IS selected, so the check above
# discriminates (the runner goes red on it, on the import, not on a claude)
lines = real_text.splitlines(keepends=True)
(d / "tests" / REAL_FILE).write_text(
    "".join(l for l in lines if not l.startswith(REAL)), encoding="utf-8")
rc, out = run(d)
check("controle: sem o marcador a suíte seleciona o arquivo e fica vermelha",
      rc == 1 and f"tests/{REAL_FILE}" in out and "arquivos rodados: 2 de 2" in out,
      out)
check("...e mesmo assim nenhum claude foi chamado",
      not (d / "claude-calls.txt").exists())
shutil.rmtree(d)

sys.exit(1 if failures else 0)
