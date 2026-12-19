#!/usr/bin/env python3
"""Contract tests: a red TEST is told apart from a compile error over the whole build output.

No third-party dependency — run with `python3 tests/test_gate_advance_failure_kind.py`.

The defect (fb-20261205-7, fb-20261207-1, fb-20261218-1): gate-advance read the
test-vs-compile distinction from the last 12 lines of the build (`tail`). Maven with
`-am` ends with the help block (`[Help 1]`, `-rf :module`), which pushes the
surefire summary and the `Failed to execute goal ...maven-surefire-plugin` line out
of that window. With no test marker left, the gate refused the test-first red
commit AND told the agent "the failure is a compilation/collection error", which
the agent repeated to the owner (WEGO-2559, DF-23).

The rule: capture-build-result classifies a FAILURE over the WHOLE output and
records `failure_kind` ("test" | "compile") and the failing test classes
(`failing_tests`). gate-advance trusts that field; a refusal on a red test says
"failing test" with the class name, and only a real compile error says
"compilation". When nothing in the output says which, the gate says it could not
tell instead of naming a cause.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from _isolated_telemetry import isolate

isolate()

REPO = Path(__file__).resolve().parent.parent
HOOKS = REPO / "common" / "hooks"

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def git(args, cwd):
    return subprocess.run(["git"] + args, cwd=str(cwd), capture_output=True, text=True)


def make_repo(path):
    path.mkdir(parents=True, exist_ok=True)
    git(["init", "-q", "-b", "main"], path)
    git(["config", "user.email", "t@t"], path)
    git(["config", "user.name", "t"], path)
    (path / "pom.xml").write_text("<project/>", encoding="utf-8")
    (path / ".gitignore").write_text(".claude/\n", encoding="utf-8")
    (path / "src/main/java").mkdir(parents=True)
    (path / "src/main/java/Foo.java").write_text("class Foo {}", encoding="utf-8")
    git(["add", "-A"], path)
    git(["commit", "-qm", "seed"], path)
    return path


def stage(repo, rel, text="x"):
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    git(["add", rel], repo)


def capture(command, output, cwd):
    """Run capture-build-result as CC does after a failed Bash call."""
    payload = {"tool_name": "Bash", "tool_input": {"command": command},
               "tool_response": "Error: Exit code 1\n" + output, "cwd": str(cwd)}
    return subprocess.run([sys.executable, str(HOOKS / "capture-build-result.py")],
                          input=json.dumps(payload), capture_output=True, text=True)


def gate(command, cwd):
    return subprocess.run(
        [sys.executable, str(HOOKS / "gate-advance.py")],
        input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command},
                          "cwd": str(cwd)}),
        capture_output=True, text=True)


def state(repo):
    return json.loads((repo / ".claude" / "last-build.json").read_text(encoding="utf-8"))


HELP_BLOCK = (
    "[ERROR] \n"
    "[ERROR] Please refer to /x/target/surefire-reports for the individual test results.\n"
    "[ERROR] Please refer to dump files (if any exist) [date].dump, [date]-jvmRun[N].dump.\n"
    "[ERROR] -> [Help 1]\n"
    "[ERROR] \n"
    "[ERROR] To see the full stack trace of the errors, re-run Maven with the -e switch.\n"
    "[ERROR] Re-run Maven using the -X switch to enable full debug logging.\n"
    "[ERROR] \n"
    "[ERROR] For more information about the errors and possible solutions, please read the following articles:\n"
    "[ERROR] [Help 1] http://cwiki.apache.org/confluence/display/MAVEN/MojoFailureException\n"
    "[ERROR] \n"
    "[ERROR] After correcting the problems, you can resume the build with the command\n"
    "[ERROR]   mvn <args> -rf :faturamento-domain\n"
)

# Maven -am, 8 assertion failures: the surefire summary sits ABOVE the help block.
MVN_AM_TEST_FAILURE = (
    "[INFO] Reactor Build Order:\n"
    "[INFO] faturamento-domain\n"
    "[INFO] -------------------------------------------------------\n"
    "[INFO]  T E S T S\n"
    "[INFO] -------------------------------------------------------\n"
    "[INFO] Running com.wego.faturamento.TransicoesAuditadasDoLoteTest\n"
    "[ERROR] Tests run: 9, Failures: 8, Errors: 0, Skipped: 0, Time elapsed: 0.21 s "
    "<<< FAILURE! -- in com.wego.faturamento.TransicoesAuditadasDoLoteTest\n"
    "[ERROR] com.wego.faturamento.TransicoesAuditadasDoLoteTest.deveAuditar -- Time elapsed: "
    "0.01 s <<< FAILURE!\n"
    "org.opentest4j.AssertionFailedError: expected: <3> but was: <2>\n"
    "[INFO] Results:\n"
    "[ERROR] Failures: \n"
    "[ERROR]   TransicoesAuditadasDoLoteTest.deveAuditar:42 expected: <3> but was: <2>\n"
    "[ERROR] Tests run: 9, Failures: 8, Errors: 0, Skipped: 0\n"
    "[INFO] BUILD FAILURE\n"
    "[INFO] Total time:  4.120 s\n"
    "[ERROR] Failed to execute goal org.apache.maven.plugins:maven-surefire-plugin:3.2.5:test "
    "(default-test) on project faturamento-domain: There are test failures.\n"
    + HELP_BLOCK
)

# Maven -am, a real compile error, same help block at the end.
MVN_AM_COMPILE_FAILURE = (
    "[INFO] Reactor Build Order:\n"
    "[INFO] faturamento-domain\n"
    "[ERROR] COMPILATION ERROR : \n"
    "[ERROR] /x/src/test/java/com/wego/FooTest.java:[3,9] cannot find symbol\n"
    "[INFO] BUILD FAILURE\n"
    "[INFO] Total time:  2.010 s\n"
    "[ERROR] Failed to execute goal org.apache.maven.plugins:maven-compiler-plugin:3.13.0:"
    "testCompile (default-testCompile) on project faturamento-domain: Compilation failure\n"
    + HELP_BLOCK.replace("surefire-reports for the individual test results",
                         "the compiler output")
)

# An assertion message that LOOKS like a compile marker must not flip the kind.
MVN_TEST_FAILURE_WITH_SCARY_MESSAGE = MVN_AM_TEST_FAILURE.replace(
    "expected: <3> but was: <2>", "expected: <undefined: field x> but was: <syntax error>")

CMD = "./mvnw -pl faturamento-domain -am -Dtest=TransicoesAuditadasDoLoteTest verify"
TEST_FILE = "src/test/java/com/wego/faturamento/TransicoesAuditadasDoLoteTest.java"

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp).resolve()

    print("\n# a. Maven -am, falha de asserção abaixo da janela de 12 linhas: grava failure_kind=test")
    ra = make_repo(tmp / "a")
    r = capture(CMD, MVN_AM_TEST_FAILURE, ra)
    st = state(ra)
    check("a: status FAILURE", st.get("status") == "FAILURE", json.dumps(st)[:300])
    check("a: failure_kind == test", st.get("failure_kind") == "test", json.dumps(st)[:400])
    check("a: failing_tests nomeia a classe",
          "TransicoesAuditadasDoLoteTest" in (st.get("failing_tests") or []),
          json.dumps(st.get("failing_tests")))

    print("\n# b. o mesmo estado libera o commit só de teste (test-first)")
    stage(ra, TEST_FILE)
    r = gate('git commit -m "test: red regression"', ra)
    check("b: exit 0", r.returncode == 0, f"exit={r.returncode} {r.stderr[:400]}")
    check("b: ALLOWED WITH WARNING", "ALLOWED WITH WARNING" in r.stderr, r.stderr[:300])

    print("\n# c. commit com produção: recusa diz teste falhando e o nome da classe, não compilação")
    stage(ra, "src/main/java/Foo.java", "class Foo { int x; }")
    r = gate('git commit -m "fix"', ra)
    check("c: exit 2", r.returncode == 2, f"exit={r.returncode} {r.stderr[:300]}")
    check("c: diz failing test", "failing test" in r.stderr, r.stderr[:600])
    # The command echoed in the refusal also carries -Dtest=<class>: require the
    # note that only failing_tests produces.
    check("c: nomeia TransicoesAuditadasDoLoteTest pela lista de testes que falharam",
          "failing test (TransicoesAuditadasDoLoteTest)" in r.stderr, r.stderr[:600])
    check("c: não fala em compilation", "compilation" not in r.stderr.lower(), r.stderr[:600])

    print("\n# d. Maven -am, erro de compilação real: failure_kind=compile e recusa fala em compilação")
    rd = make_repo(tmp / "d")
    capture(CMD, MVN_AM_COMPILE_FAILURE, rd)
    st = state(rd)
    check("d: failure_kind == compile", st.get("failure_kind") == "compile", json.dumps(st)[:400])
    stage(rd, TEST_FILE)
    r = gate('git commit -m "test"', rd)
    check("d: exit 2", r.returncode == 2, f"exit={r.returncode} {r.stderr[:300]}")
    check("d: diz que é erro de compilação (não 'could not tell')",
          "is a compilation/collection error" in r.stderr
          and "could not tell" not in r.stderr, r.stderr[:500])

    print("\n# e. mensagem de asserção com cara de erro de compilação continua sendo teste")
    re_ = make_repo(tmp / "e")
    capture(CMD, MVN_TEST_FAILURE_WITH_SCARY_MESSAGE, re_)
    check("e: failure_kind == test", state(re_).get("failure_kind") == "test",
          json.dumps(state(re_))[:400])

    print("\n# f. saída sem nenhum marcador: o gate não inventa a causa")
    rf = make_repo(tmp / "f")
    (rf / ".claude").mkdir(exist_ok=True)
    (rf / ".claude" / "last-build.json").write_text(json.dumps({
        "status": "FAILURE", "at": "2026-12-19T10:00:00+00:00", "command": CMD,
        "kind": "maven", "tail": "[ERROR] -> [Help 1]\n[ERROR]   mvn <args> -rf :x"}),
        encoding="utf-8")
    stage(rf, TEST_FILE)
    r = gate('git commit -m "test"', rf)
    check("f: exit 2 (fail-closed)", r.returncode == 2, f"exit={r.returncode} {r.stderr[:300]}")
    check("f: não afirma compilation/collection error",
          "is a compilation/collection error" not in r.stderr, r.stderr[:600])
    check("f: diz que não deu para saber", "could not tell" in r.stderr, r.stderr[:600])

    print("\n# g. um segundo build regrava o last-build.json")
    rg = make_repo(tmp / "g")
    capture(CMD, MVN_AM_COMPILE_FAILURE, rg)
    first = state(rg)
    capture(CMD, MVN_AM_TEST_FAILURE, rg)
    second = state(rg)
    check("g: failure_kind passou de compile para test",
          (first.get("failure_kind"), second.get("failure_kind")) == ("compile", "test"),
          f"{first.get('failure_kind')} -> {second.get('failure_kind')}")

print("\n# h. cada forma de linha do Maven basta sozinha para nomear a classe")
sys.path.insert(0, str(HOOKS))
import _failkind as F  # noqa: E402
only_in_line = ("[ERROR] Tests run: 2, Failures: 1, Errors: 0, Skipped: 0, Time elapsed: 0.1 s "
                "<<< FAILURE! -- in com.x.SoNaLinhaDoRunnerTest\n")
only_results = "[ERROR] Failures: \n[ERROR]   SoNoResumoTest.deveX:17 expected: <1> but was: <2>\n"
check("h: linha '<<< FAILURE! -- in' sozinha",
      F.failing_tests(only_in_line) == ["SoNaLinhaDoRunnerTest"], F.failing_tests(only_in_line))
check("h: linha do resumo 'Failures:' sozinha",
      F.failing_tests(only_results) == ["SoNoResumoTest"], F.failing_tests(only_results))
check("h: pytest FAILED path::name",
      F.failing_tests("FAILED tests/test_x.py::test_a - assert 1 == 2\n") == ["tests/test_x.py"])

print()
if FAILURES:
    print(f"{len(FAILURES)} failure(s): {', '.join(FAILURES)}")
    sys.exit(1)
print("all ok")
