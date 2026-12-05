#!/usr/bin/env python3
"""cepa-doctor and the launch of `cepa run` check clone integrity (fb-20261205-5):
missing git objects (repair from origin, or refuse), `.git` in a synced folder,
local main ahead of origin.

Run: python3 tests/test_doctor_clone_integrity.py
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DOCTOR = REPO / "common" / "bin" / "cepa-doctor"
sys.path.insert(0, str(REPO / "common" / "hooks"))
import _clonecheck as CC  # noqa: E402

FAILURES = []
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_cepa_until as base  # noqa: E402


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}   {detail}")
        FAILURES.append(name)


def sh(args, cwd, **kw):
    return subprocess.run(args, cwd=str(cwd), capture_output=True, text=True, **kw)


def git(root, *args):
    r = sh(["git", "-c", "user.email=t@t", "-c", "user.name=t"] + list(args), root)
    assert r.returncode == 0, (args, r.stderr)
    return r.stdout.strip()


def build(tmp, with_origin=True, name="clone"):
    """A clone with a local bare as origin; main pushed."""
    tmp = Path(tmp).resolve()
    root = tmp / name
    root.mkdir()
    git(root, "init", "-q", "-b", "main", ".")
    (root / "a.txt").write_text("conteudo unico do blob alfa\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "base")
    if with_origin:
        bare = tmp / "origin.git"
        sh(["git", "clone", "--bare", "-q", str(root), str(bare)], tmp)
        git(root, "remote", "add", "origin", str(bare))
        git(root, "fetch", "-q", "origin")
        git(root, "branch", "-u", "origin/main", "main")
    return root


def delete_blob(root):
    sha = git(root, "rev-parse", "HEAD:a.txt")
    (root / ".git" / "objects" / sha[:2] / sha[2:]).chmod(0o644)
    (root / ".git" / "objects" / sha[:2] / sha[2:]).unlink()
    return sha


def doctor(root, home=None, extra=(), tmpdir=None):
    env = dict(os.environ, CEPA_DOCTOR_INSTALL="off")
    if tmpdir:
        env["TMPDIR"] = str(tmpdir)
    if home:
        env["HOME"] = str(home)
    p = sh([sys.executable, str(DOCTOR), "--projeto", *extra], root, env=env, timeout=180)
    return p.stdout + p.stderr


# 1a. missing object, origin has it: warns, --fix copies it back
with tempfile.TemporaryDirectory() as tmp:
    root = build(tmp)
    sha = delete_blob(root)
    out = doctor(root)
    check("objeto ausente → aviso no doctor", "objeto(s) do git ausente(s)" in out, out[-600:])
    check("...com --fix o objeto volta",
          (doctor(root, extra=("--fix",)) and CC.missing_objects(str(root)) == ([], None)),
          out[-300:])
    check("...e o blob foi restaurado de fato",
          git(root, "cat-file", "-p", sha) == "conteudo unico do blob alfa")

# 1b. missing object, origin lacks it too: error naming it; launch check refuses
with tempfile.TemporaryDirectory() as tmp:
    root = build(tmp)
    (root / "b.txt").write_text("so existe local\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "local only")
    sha = git(root, "rev-parse", "HEAD:b.txt")
    p = root / ".git" / "objects" / sha[:2] / sha[2:]
    p.chmod(0o644)
    p.unlink()
    status, left, note = CC.check_objects(str(root), repair=True)
    check("origin sem o objeto → status missing nomeando o sha",
          status == "missing" and sha in left, f"{status} {left}")
    own_tmp = Path(tmp) / "meutmp"
    own_tmp.mkdir()
    out = doctor(root, extra=("--fix",), tmpdir=own_tmp)
    check("doctor --fix reporta que o origin também não tem",
          "seguem ausentes" in out and sha[:12] in out, out[-600:])
    # the temporary bare clone is gone (the doctor ran with its own TMPDIR)
    check("clone bare temporário apagado", list(own_tmp.iterdir()) == [],
          str(list(own_tmp.iterdir())))

# 1b2. origin points to a path that does not exist: clone fails, object stays missing
with tempfile.TemporaryDirectory() as tmp:
    root = build(tmp)
    sha = delete_blob(root)
    git(root, "remote", "set-url", "origin", str(Path(tmp) / "nao-existe.git"))
    out = doctor(root, extra=("--fix",))
    check("origin inexistente → 'não consegui clonar o origin' e objeto segue ausente",
          "não consegui clonar o origin" in out and CC.missing_objects(str(root))[0] == [sha],
          out[-500:])

# 1c. no origin: reports without repairing, error
with tempfile.TemporaryDirectory() as tmp:
    root = build(tmp, with_origin=False)
    delete_blob(root)
    out = doctor(root)
    check("sem origin → erro (não há de onde reparar)",
          "não tem origin" in out and "✗" in out, out[-600:])
    check("sem origin → checagem de commits não enviados pulada com aviso curto",
          "checagem pulada" in out, out[-600:])

# 1d. .DS_Store in refs: fsck fails with no missing line → not a missing object
with tempfile.TemporaryDirectory() as tmp:
    root = build(tmp)
    (root / ".git" / "refs" / ".DS_Store").write_bytes(b"\x00\x01junk")
    miss, err = CC.missing_objects(str(root))
    check(".DS_Store em refs não vira objeto ausente", miss == [] and err is None, f"{miss} {err}")
    out = doctor(root)
    check("...e o doctor diz íntegro", "objetos do git íntegros" in out, out[-600:])

def doctor_rc(root, home=None, extra=(), env_extra=None):
    env = dict(os.environ, CEPA_DOCTOR_INSTALL="off")
    env.update(env_extra or {})
    if home:
        env["HOME"] = str(home)
    p = sh([sys.executable, str(DOCTOR), "--projeto", *extra], root, env=env, timeout=180)
    return p.returncode, p.stdout + p.stderr


def fake_git_dir(tmp):
    """A `git` that fails only `fsck` (exit 129) and forwards everything else."""
    import shutil
    d = Path(tmp) / "fakegit-doctor"
    d.mkdir()
    g = d / "git"
    g.write_text('#!/bin/sh\nfor a in "$@"; do\n  if [ "$a" = fsck ]; then\n'
                 '    echo "fsck simulado falhou" >&2; exit 129; fi\ndone\n'
                 f'exec {shutil.which("git")} "$@"\n', encoding="utf-8")
    g.chmod(0o755)
    return d


# 2. doctor, fsck failing: "não consegui checar", never "íntegros"
with tempfile.TemporaryDirectory() as tmp:
    root = build(tmp)
    fk = fake_git_dir(tmp)
    rc, out = doctor_rc(root, env_extra={"PATH": f"{fk}:{os.environ['PATH']}"})
    check("doctor com fsck falhando → 'não consegui checar'", "não consegui checar" in out, out[-500:])
    check("...e não diz íntegro", "objetos do git íntegros" not in out, out[-500:])

# 3, 7, 8. without --fix nothing is written; severity is warning; module repair=False
with tempfile.TemporaryDirectory() as tmp:
    root = build(tmp)
    sha = delete_blob(root)
    rc, out = doctor_rc(root)
    check("doctor sem --fix não grava objetos", CC.missing_objects(str(root))[0] == [sha],
          str(CC.missing_objects(str(root))))
    check("origin com os objetos → aviso (⚠), não erro (✗), e saída != 2",
          "⚠ [clone] 1 objeto(s) do git ausente(s)" in out and "✗ [clone]" not in out
          and rc != 2, f"rc={rc} {out[-500:]}")
    st, miss, _n = CC.check_objects(str(root), repair=False)
    check("check_objects(repair=False) não repara",
          st == "missing" and CC.missing_objects(str(root))[0] == [sha], f"{st}")

# 6. --fix: total repair vs partial repair
with tempfile.TemporaryDirectory() as tmp:
    root = build(tmp)
    delete_blob(root)
    rc, out = doctor_rc(root, extra=("--fix",))
    check("--fix com reparo total → 'Corrigido automaticamente' e nada em 'não deu'",
          "## Corrigido automaticamente" in out and "copiados de volta" in out
          and "Tentei corrigir e não deu" not in out
          and CC.missing_objects(str(root)) == ([], None), f"rc={rc} {out[-600:]}")

with tempfile.TemporaryDirectory() as tmp:
    root = build(tmp)
    (root / "b.txt").write_text("so existe local\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "local only")
    shas = [git(root, "rev-parse", "HEAD:a.txt"), git(root, "rev-parse", "HEAD:b.txt")]
    for sh_ in shas:
        q = root / ".git" / "objects" / sh_[:2] / sh_[2:]
        q.chmod(0o644)
        q.unlink()
    rc, out = doctor_rc(root, extra=("--fix",))
    left = CC.missing_objects(str(root))[0]
    check("--fix com reparo parcial → 'Tentei corrigir e não deu', só o ausente no origin segue",
          "Tentei corrigir e não deu" in out and "seguem ausentes" in out
          and left == [shas[1]], f"rc={rc} left={left} {out[-600:]}")

# 4. cepa run --dry-run does not repair, and still refuses
with tempfile.TemporaryDirectory() as tmp:
    root = base.build_repo(tmp, [base.item("a1")])
    bare = Path(tmp).resolve() / "origin.git"
    sh(["git", "clone", "--bare", "-q", str(root), str(bare)], tmp)
    git(root, "remote", "add", "origin", str(bare))
    git(root, "fetch", "-q", "origin")
    binv = base.fake_claude(tmp, "marca(primeiro_pendente(), status='done')")
    plan = root / ".claude" / "programs" / "fila" / "plan.yaml"
    sha = git(root, "rev-parse", "HEAD^{tree}")
    objp = root / ".git" / "objects" / sha[:2] / sha[2:]
    objp.chmod(0o644)
    objp.unlink()
    p, _calls = base.run_until(root, binv, plan, ["--for", "2h", "--dry-run"])
    check("--dry-run não repara e sai 2 nomeando o objeto",
          p.returncode == 2 and sha in p.stderr
          and CC.missing_objects(str(root))[0] == [sha], f"{p.returncode} {p.stderr[-400:]}")

# 9/10. HOME itself reached through a symlink; clone path through a symlink
with tempfile.TemporaryDirectory() as tmp:
    real_home = Path(tmp).resolve() / "homereal"
    (real_home / "Insync" / "conta").mkdir(parents=True)
    home_link = Path(tmp).resolve() / "homelink"
    home_link.symlink_to(real_home)
    root = build(real_home / "Insync" / "conta")
    out = doctor(root, home=home_link)
    check("HOME é symlink para a pasta real → aviso", "pasta sincronizada" in out, out[-500:])
    gd = Path(tmp).resolve() / "gdlink"
    gd.symlink_to(root / ".git")
    out = doctor(root, home=real_home) if False else None
    rc, out = doctor_rc(root, home=real_home, env_extra={"GIT_DIR": str(gd)})
    check("GIT_DIR passando por symlink → aviso", "pasta sincronizada" in out, out[-500:])

# 1e. fsck that does not run is never "íntegro"
with tempfile.TemporaryDirectory() as tmp:
    root = build(tmp)
    old = os.environ.get("GIT_DIR")
    os.environ["GIT_DIR"] = str(Path(tmp) / "nao-existe")
    try:
        miss, err = CC.missing_objects(str(root))
    finally:
        if old is None:
            del os.environ["GIT_DIR"]
        else:
            os.environ["GIT_DIR"] = old
    check("fsck com falha (GIT_DIR inválido) → (None, motivo)", miss is None and err, f"{miss} {err}")
    import subprocess as _sp
    real = _sp.run

    def boom(*a, **k):
        raise _sp.TimeoutExpired("git", 1)
    _sp.run = boom
    try:
        miss, err = CC.missing_objects(str(root))
        st = CC.check_objects(str(root), repair=False)[0]
    finally:
        _sp.run = real
    check("fsck com timeout → (None, motivo) e status error", miss is None and st == "error",
          f"{miss} {err} {st}")

# 2. .git inside a synced folder
with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp).resolve() / "home"
    (home / "Insync" / "conta").mkdir(parents=True)
    root = build(home / "Insync" / "conta")
    out = doctor(root, home=home)
    check("clone em ~/Insync → aviso com a saída",
          "pasta sincronizada" in out and "ignorar `.git`" in out, out[-600:])
    root2 = build(Path(tmp).resolve() / "fora", name="c2") if (Path(tmp) / "fora").mkdir() is None else None
    out2 = doctor(root2, home=home)
    check("clone fora das pastas sincronizadas → sem aviso", "pasta sincronizada" not in out2, out2[-600:])

# 2b. ~/Insync is itself a symlink
with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp).resolve() / "home"
    real_sync = Path(tmp).resolve() / "discoreal"
    (real_sync / "conta").mkdir(parents=True)
    home.mkdir()
    (home / "Insync").symlink_to(real_sync)
    root = build(real_sync / "conta")
    out = doctor(root, home=home)
    check("~/Insync symlink → aviso de pasta sincronizada", "pasta sincronizada" in out, out[-600:])

# 2c. every synced root, a symlinked access, and a worktree outside whose common dir is inside
for rel in ("Insync", "Library/CloudStorage", "Dropbox", "Library/Mobile Documents"):
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve() / "home"
        (home / rel / "conta").mkdir(parents=True)
        root = build(home / rel / "conta")
        out = doctor(root, home=home)
        check(f"clone em ~/{rel} → aviso e saída",
              "pasta sincronizada" in out and "ignorar `.git`" in out, out[-500:])

with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp).resolve() / "home"
    (home / "Insync" / "conta").mkdir(parents=True)
    root = build(home / "Insync" / "conta")
    link = Path(tmp).resolve() / "atalho"
    link.symlink_to(root)
    out = doctor(link, home=home)
    check("clone acessado por symlink para dentro da pasta sincronizada → aviso e saída",
          "pasta sincronizada" in out and "ignorar `.git`" in out, out[-500:])

with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp).resolve() / "home"
    (home / "Insync" / "conta").mkdir(parents=True)
    root = build(home / "Insync" / "conta")
    wt = Path(tmp).resolve() / "fora" / "wt"
    wt.parent.mkdir()
    git(root, "worktree", "add", "-q", "-b", "wtbranch", str(wt))
    out = doctor(wt, home=home)
    check("worktree fora da pasta, common dir dentro → aviso e saída",
          "pasta sincronizada" in out and "ignorar `.git`" in out, out[-500:])

# 3. main ahead of origin
with tempfile.TemporaryDirectory() as tmp:
    root = build(tmp)
    out = doctor(root)
    check("main em dia com origin → sem aviso", "commit(s) à frente do origin" not in out, out[-600:])
    (root / "c.txt").write_text("novo\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "nao enviado")
    out = doctor(root)
    check("main à frente do origin → aviso com a contagem",
          "1 commit(s) à frente do origin" in out, out[-600:])

# 4. launch of `cepa run`: refuses naming the missing object, launches once repaired

with tempfile.TemporaryDirectory() as tmp:
    root = base.build_repo(tmp, [base.item("a1")])
    binv = base.fake_claude(tmp, "marca(primeiro_pendente(), status='done')")
    plan = root / ".claude" / "programs" / "fila" / "plan.yaml"
    sha = git(root, "rev-parse", "HEAD:README.md") if (root / "README.md").exists() \
        else git(root, "rev-parse", "HEAD^{tree}")
    kind = git(root, "cat-file", "-t", sha)
    objp = root / ".git" / "objects" / sha[:2] / sha[2:]
    objp.chmod(0o644)
    objp.unlink()
    p, _calls = base.run_until(root, binv, plan, ["--for", "2h"])
    check("largada recusa com objeto ausente e sem origin",
          p.returncode == 2 and sha in p.stderr, f"{p.returncode} {p.stderr[-400:]}")

# 4b. fsck failing during the launch, through the CLI (a fake `git` that fails only fsck)
import shutil  # noqa: E402

with tempfile.TemporaryDirectory() as tmp:
    root = base.build_repo(tmp, [base.item("a1")])
    binv = base.fake_claude(tmp, "marca(primeiro_pendente(), status='done')")
    plan = root / ".claude" / "programs" / "fila" / "plan.yaml"
    fakegit = Path(tmp) / "fakegit"
    fakegit.mkdir()
    g = fakegit / "git"
    g.write_text('#!/bin/sh\nfor a in "$@"; do\n  if [ "$a" = fsck ]; then\n'
                 '    echo "fsck simulado falhou" >&2; exit 129; fi\ndone\n'
                 f'exec {shutil.which("git")} "$@"\n', encoding="utf-8")
    g.chmod(0o755)
    p, _calls = base.run_until(root, binv, plan, ["--for", "2h"],
                               extra_env={"PATH": f"{fakegit}:{os.environ['PATH']}"})
    check("largada com fsck falhando → código 2 e 'could not check'",
          p.returncode == 2 and "could not check" in p.stderr,
          f"{p.returncode} {p.stderr[-400:]}")

# 5. launch with origin that has the object: repairs and does not refuse for it
with tempfile.TemporaryDirectory() as tmp:
    root = base.build_repo(tmp, [base.item("a1")])
    bare = Path(tmp).resolve() / "origin.git"
    sh(["git", "clone", "--bare", "-q", str(root), str(bare)], tmp)
    git(root, "remote", "add", "origin", str(bare))
    git(root, "fetch", "-q", "origin")
    binv = base.fake_claude(tmp, "marca(primeiro_pendente(), status='done')")
    plan = root / ".claude" / "programs" / "fila" / "plan.yaml"
    sha = git(root, "rev-parse", "HEAD^{tree}")
    objp = root / ".git" / "objects" / sha[:2] / sha[2:]
    objp.chmod(0o644)
    objp.unlink()
    p, _calls = base.run_until(root, binv, plan, ["--for", "2h"])
    check("largada repara do origin e não recusa por objeto ausente",
          "copied back from origin" in p.stdout + p.stderr
          and "missing" not in p.stderr, f"{p.returncode} {(p.stdout + p.stderr)[-500:]}")
    check("...o objeto voltou", CC.missing_objects(str(root)) == ([], None))

if FAILURES:
    print(f"\n{len(FAILURES)} falha(s)")
    sys.exit(1)
print("\ntudo ok")
