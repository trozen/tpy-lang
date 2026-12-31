"""`scripts/new_thir/run_frozen.py` over made-up tests, one or more per verdict.

Lives beside the case suite because the sdist ships `tpyc/` without `scripts/`,
hence the skip.
"""
import dataclasses
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import pytest

import conftest
from tpyc.testing import needs_backend
from tpyc.toolchain import _derive_c_compiler

_REPO = Path(__file__).resolve().parents[1]
_SCRIPT = _REPO / "scripts" / "new_thir" / "run_frozen.py"
if not _SCRIPT.exists():
    pytest.skip("scripts/new_thir is not part of this checkout", allow_module_level=True)
sys.path.insert(0, str(_SCRIPT.parent))
import run_frozen as rf  # noqa: E402

_needs_build = pytest.mark.skipif(
    shutil.which("cmake") is None or conftest.exec_is_cross() or conftest.host_os() != "linux",
    reason="builds with cmake, runs under the sanitizers of a Linux toolchain")

_INCLUDES = '__tpy__ = {"includes": ["native_types.hpp"]}\n'
_NATIVE = _INCLUDES + """from tpy import int32
from tpy.extern import native

@native("made_up::act")
def act(n: int32) -> int32: ...

"""
_WARNING = "copies P into owned storage; use copy() to make this explicit"
_WARNS = """from tpy import int32

class P:
    n: int32
    def __init__(self, n: int32) -> None:
        self.n = n

def main() -> None:
    p = P(1)
    ps = [P(0)]
    ps.append(p)
    p.n = 5
    print(ps[1].n)

main()
"""
_IMPORTS_SYS = "import sys\n"
_RAISES = '''def main() -> None:
    print("one")
    raise ValueError("two")

main()
'''
_REFUSED = 'def f() -> int:\n    return missing\n\nprint(f())\n'
_REFUSED_ERROR = "main.py:2: error: Undefined variable: 'missing'\n"


@dataclass
class MadeUp:
    """A test directory's files, and what the runner must say about it."""
    verdict: str
    reason: str
    main: str
    output: str = ""
    native: str = ""
    diag: str = ""
    panic: str | None = None
    refused: bool = False
    evidence: str = ""
    settings: rf.Settings = field(default_factory=rf.Settings)
    status: int = 0
    stderr: str = ""
    files: dict[str, str] = field(default_factory=dict)


def _native(body: str) -> str:
    return ("#pragma once\n#include <cstdint>\n#include <cstdlib>\n#include <vector>\n"
            f"namespace made_up {{ inline int32_t act(int32_t n) {{ {body} }} }}\n")


# Reads a freed byte through a volatile pointer, so no optimization drops it.
_FREED = _native("int32_t* p = new int32_t(n); int32_t* volatile q = p; delete p; "
                 "volatile int32_t seen = *q; (void)seen; return n;")
_PAST_END = _native("std::vector<int32_t> v; v.reserve(8); v.push_back(n); "
                    "int32_t* volatile q = v.data(); volatile int32_t seen = q[3]; (void)seen; return n;")
_OVERFLOW = _native("volatile int32_t big = 2147483647; volatile int32_t seen = big + n; (void)seen; return n;")

_BUILT = {
    "right": MadeUp(rf.RIGHT, "", 'print("one")\n', "one\n"),
    "native": MadeUp(rf.RIGHT, "", _NATIVE + "print(act(3))\n", "4\n", native=_native("return n + 1;")),
    "panic_right": MadeUp(rf.RIGHT, "", _RAISES, "one\n",
                          panic="TurboPython panic: uncaught tpy::ValueError: two\n", status=1),
    "expected_warning": MadeUp(rf.RIGHT, "", _WARNS, "1\n", diag=f"main.py:11: warning: {_WARNING}\n"),
    "output": MadeUp(rf.WRONG, "output differs", 'print("one")\n', "two\n", evidence="+one"),
    "abort_after_output": MadeUp(rf.WRONG, "exit status -6, expected 0", _NATIVE + "print(act(3))\nact(4)\n", "3\n",
                                 native=_native("if (n == 4) std::abort(); return n;")),
    "raise_after_output": MadeUp(rf.WRONG, "exit status 1, expected 0",
                                 _RAISES, "one\n", evidence="ValueError: two"),
    "panic_missing": MadeUp(rf.WRONG, "exit status 0, expected 1", 'print("one")\n', "one\n", panic="x\n", status=1),
    "panic_text": MadeUp(rf.WRONG, "panic text differs", _RAISES, "one\n",
                         panic="TurboPython panic: uncaught tpy::ValueError: three\n", status=1, evidence="ValueError: two"),
    "panic_output": MadeUp(rf.WRONG, "output differs", _RAISES,
                           panic="TurboPython panic: uncaught tpy::ValueError: two\n", status=1, evidence="+one"),
    "silent": MadeUp(rf.DIAGNOSTICS, "", 'print("one")\n', "one\n",
                     diag=f"main.py:1: warning: {_WARNING}\n", evidence="missing: main.py:1"),
    "warned_unasked": MadeUp(rf.DIAGNOSTICS, "", _WARNS, "1\n", evidence="not expected: main.py:11"),
    "warned_and_different": MadeUp(rf.WRONG, "output differs", _WARNS, "5\n",
                                   diag=f"main.py:11: warning: {_WARNING}\n"),
    "stdin": MadeUp(rf.RIGHT, "", "print(input())\n", "from the file\n", files={"src/input.txt": "from the file\n"}),
    "default_int": MadeUp(rf.RIGHT, "", "x = 2147483647\nprint(x + 1)\n", "2147483648\n",
                          files={"options.json": '{"default_int": "int64"}'}),
    "own_cpp": MadeUp(rf.RIGHT, "", _NATIVE.replace(_INCLUDES, "") + "print(act(3))\n", "4\n",
                      native="#pragma once\n#include <cstdint>\nnamespace made_up { int32_t act(int32_t n); }\n",
                      files={"src/act.cpp": "namespace made_up { int32_t act(int32_t n) { return n + 1; } }\n"}),
    "endless": MadeUp(rf.WRONG, "did not finish", 'print("one")\nwhile True:\n    pass\n', "one\n",
                      settings=rf.Settings(run_limit=2)),
    "freed": MadeUp(rf.MEMORY, "heap-use-after-free", _NATIVE + "print(act(3))\n", "3\n", native=_FREED),
    "past_end": MadeUp(rf.MEMORY, "container-overflow", _NATIVE + "print(act(3))\n", "3\n", native=_PAST_END),
    "overflow": MadeUp(rf.MEMORY, "signed integer overflow: 2147483647 + 3 cannot be represented in type 'int'",
                       _NATIVE + "print(act(3))\n", "3\n", native=_OVERFLOW),
    "refused_program": MadeUp(rf.NO_BUILD, "tpyc refuses it", _REFUSED, "1\n", evidence=_REFUSED_ERROR.strip()),
    "bad_cpp": MadeUp(rf.NO_BUILD, "the C++ does not build", _NATIVE + "print(act(3))\n", "3\n",
                      native=_native("return no_such_name;"), evidence="no_such_name"),
}
_NOT_YET_COMPILED = {
    "native", "panic_right", "expected_warning", "abort_after_output", "raise_after_output",
    "panic_text", "panic_output", "warned_unasked", "warned_and_different", "stdin",
    "freed", "past_end", "overflow", "bad_cpp"}
_COMPILED_ONLY = {
    "error_right": MadeUp(rf.RIGHT, "", _REFUSED, diag=_REFUSED_ERROR, refused=True),
    # tpyc drops the warnings of a program it refuses.
    "error_warning_dropped": MadeUp(rf.RIGHT, "", _REFUSED, refused=True,
                                    diag="main.py:1: warning: a warning\n" + _REFUSED_ERROR),
    "error_other_line": MadeUp(rf.DIAGNOSTICS, "refused with another error", _REFUSED, refused=True,
                               diag=_REFUSED_ERROR.replace(":2:", ":3:"), evidence="missing: main.py:3"),
    "error_other_text": MadeUp(rf.DIAGNOSTICS, "refused with another error", _REFUSED, refused=True,
                               diag="main.py:2: error: something else\n"),
    "unknown_option": MadeUp(rf.TOOL, "options.json keys", 'print("one")\n', "one\n",
                             files={"options.json": '{"plugin": "x.py"}'}),
    "bad_options": MadeUp(rf.TOOL, "invalid JSON", 'print("one")\n', "one\n", files={"options.json": "{"}),
    "unknown_expected": MadeUp(rf.TOOL, "diag.txt holds", 'print("one")\n', "one\n", diag="something\n"),
}


# Programs in C++ alone, handed over by a stand-in for tpyc: how they end is
# what the runner has to notice.
@dataclass
class Program:
    verdict: str
    reason: str
    body: str
    output: str = ""
    panic: str | None = None
    status: int = 0
    stderr: str = ""
    settings: dict[str, float] = field(default_factory=dict)
    kept: bool = True


_OVERFLOWS = "volatile int big = 2147483647; volatile int n = big + 1; (void)n;"
_OVERFLOW_TEXT = "signed integer overflow: 2147483647 + 1 cannot be represented in type 'int'"
_PROGRAMS = {
    "right": Program(rf.RIGHT, "", 'puts("one");', "one\n"),
    "empty_directory": Program(rf.RIGHT, "", 'puts(std::filesystem::is_empty(".") ? "yes" : "no");', "yes\n"),
    "stderr": Program(rf.RIGHT, "", 'fputs("two\\n", stderr);', stderr="two\n"),
    "stderr_lost": Program(rf.WRONG, "stderr differs", "", stderr="two\n"),
    "stderr_unknown": Program(rf.WRONG, "stderr differs", 'fputs("two\\n", stderr);'),
    "status": Program(rf.RIGHT, "", 'fputs("two\\n", stderr); return 2;', panic="two\n", status=2),
    "status_other": Program(rf.WRONG, "exit status 1, expected 2", 'fputs("two\\n", stderr); return 1;',
                            panic="two\n", status=2),
    "status_unrecorded": Program(rf.WRONG, "exit status 2, expected 0", 'fputs("two\\n", stderr); return 2;',
                                 panic="two\n"),
    "panic_then_abort": Program(rf.WRONG, "exit status -6, expected 2",
                                'fputs("two\\n", stderr); fflush(stderr); std::abort();', panic="two\n", status=2),
    "abort_as_today": Program(rf.RIGHT, "", 'fputs("two\\n", stderr); std::abort();', panic="two\n", status=-6),
    "killed": Program(rf.WRONG, "exit status -9, expected 0", "raise(SIGKILL);", kept=False),
    # Nothing can be read of the report, so its exit status has to tell.
    "undefined_unseen": Program(rf.WRONG, "exit status 1, expected 0", f"close(2); {_OVERFLOWS}"),
    "undefined_after_text": Program(rf.MEMORY, _OVERFLOW_TEXT, f'fputs("no newline", stderr); {_OVERFLOWS}'),
    "undefined_in_a_panic": Program(rf.MEMORY, _OVERFLOW_TEXT, f'fputs("two\\n", stderr); {_OVERFLOWS}',
                                    panic="two\n", status=1),
    "undefined_and_not_text": Program(rf.MEMORY, _OVERFLOW_TEXT,
                                      f'puts("\\xff"); fputs("\\xff", stderr); {_OVERFLOWS}'),
    "undefined_then_endless": Program(rf.MEMORY, _OVERFLOW_TEXT, f"if (!fork()) {{ {_OVERFLOWS} }} pause();",
                                      settings={"run_limit": 3}),
    "not_text": Program(rf.WRONG, "output is not text", 'puts("\\xff");', "\ufffd\n"),
    "stderr_not_text": Program(rf.WRONG, "stderr is not text", 'fputs("\\xff\\n", stderr);', stderr="\ufffd\n"),
    "after_return": Program(rf.MEMORY, "stack-use-after-return",
                            "struct A { [[gnu::noinline]] static int* f() { int n = 1; int* volatile p = &n; return p; } };"
                            " volatile int seen = *A::f(); (void)seen;"),
    # The machine's fault as well as the program's: not kept.
    "no_memory_left": Program(rf.MEMORY, "unknown report",
                              "rlimit none{1 << 20, 1 << 20}; setrlimit(RLIMIT_AS, &none); "
                              "for (;;) { char* volatile p = static_cast<char*>(malloc(50 << 20)); *p = 1; }",
                              kept=False),
    "too_much_memory": Program(rf.MEMORY, "allocation-size-too-big",
                             "volatile size_t n = size_t(1) << 60; void* volatile p = malloc(n); free(p);"),
}


@pytest.fixture(autouse=True)
def _own_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TPYC_SHARED_CACHE_DIR", str(tmp_path / "cache"))


def _write(cases: Path, name: str, made: MadeUp) -> rf.FrozenTest:
    case_dir = cases / "made_up" / name
    files = {"src/main.py": made.main, "expected/diag.txt": made.diag, **made.files}
    if made.native:
        files["src/native_types.hpp"] = made.native
    if made.output:
        files["expected/output.txt"] = made.output
    if made.panic is not None:
        files["expected/panic.txt"] = made.panic
    for rel, text in files.items():
        (case_dir / rel).parent.mkdir(parents=True, exist_ok=True)
        (case_dir / rel).write_text(text)
    return rf.FrozenTest(f"made_up/{name}", case_dir, made.refused, rf.digest_of(case_dir),
                         made.status, made.stderr)


def _check(tmp_path: Path, name: str, made: MadeUp) -> None:
    test = _write(tmp_path / "cases", name, made)
    results, complete = rf.judge_all([test], made.settings, 1, None)
    result = results[test.name]
    assert complete
    said = f"{result.verdict}: {result.reason}\n{result.evidence}"
    assert result.verdict == made.verdict, said
    assert made.reason in result.reason if made.reason else not result.reason, said
    assert made.evidence in result.evidence, said
    kept = made.verdict != rf.TOOL and result.reason != "did not finish"
    assert result.lasting == kept
    assert len(list((tmp_path / "cache" / "new-thir-frozen").glob("*"))) == kept


def _stand_in(directory: Path, *, sources: dict[str, str] | None = None, libraries: str = "", err: str = "",
              out: str = "", code: int = 0) -> tuple[str, ...]:
    """A tpyc that leaves `sources` and prints `out` and `err`, whatever the
    program."""
    generated = directory / "stand_in"
    generated.mkdir(parents=True)
    for name, text in (sources or {}).items():
        (generated / name).write_text(text)
    listed = " ".join(f"${{CMAKE_CURRENT_LIST_DIR}}/{name}" for name in sources or {})
    (generated / "sources.cmake").write_text(
        f"set(TPYC_SOURCES {listed})\nset(TPYC_LIBRARIES {libraries})\nset(TPYC_CXX_STANDARD 23)\n")
    script = directory / "stand_in.py"
    script.write_text(
        "import os, shutil, signal, sys\n"
        f"shutil.copytree({str(generated)!r}, sys.argv[sys.argv.index('-o') + 1])\n"
        f"sys.stdout.write({out!r}); sys.stderr.write({err!r})\nsys.stdout.flush(); sys.stderr.flush()\n"
        f"os.kill(os.getpid(), {-code}) if {code} < 0 else sys.exit({code})\n")
    return (sys.executable, str(script))


_MAIN = ("#include <csignal>\n#include <cstdio>\n#include <cstdlib>\n#include <filesystem>\n"
         "#include <sys/resource.h>\n"
         "#include <unistd.h>\nint main() {{ {} }}\n")


def _judge(tmp_path: Path, made: MadeUp) -> rf.Result:
    test = _write(tmp_path / "cases", "test", made)
    return rf.judge_all([test], made.settings, 1, None)[0][test.name]


@_needs_build
@pytest.mark.parametrize("name", _PROGRAMS)
def test_how_a_program_ends(tmp_path: Path, name: str) -> None:
    program = _PROGRAMS[name]
    # The space: a path in a report, or in an option, may hold one.
    tpyc = _stand_in(tmp_path / "a dir", sources={"main.cpp": _MAIN.format(program.body)})
    made = MadeUp(program.verdict, program.reason, "", program.output, panic=program.panic, status=program.status,
                  stderr=program.stderr, settings=rf.Settings(tpyc=tpyc, **program.settings))
    result = _judge(tmp_path, made)
    assert (result.verdict, program.reason in result.reason) == (program.verdict, True), result
    assert result.lasting == program.kept


@_needs_build
def test_a_work_directory_with_a_space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "a dir").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "a dir"))
    for name, body, verdict in (("one", 'puts("one");', rf.RIGHT), ("two", f'puts("one"); {_OVERFLOWS}', rf.MEMORY),
                                ("three", 'puts("one"); free(malloc(1)); int* p = new int(1); int* volatile q = p; '
                                          "delete p; volatile int n = *q; (void)n;", rf.MEMORY)):
        tpyc = _stand_in(tmp_path / name, sources={"main.cpp": _MAIN.format(body)})
        result = _judge(tmp_path / name, MadeUp("", "", "", "one\n", settings=rf.Settings(tpyc=tpyc)))
        assert result.verdict == verdict, result


@_needs_build
def test_c_sources_and_libraries_of_the_build(tmp_path: Path) -> None:
    """The C code is checked too, and what TPYC_LIBRARIES holds is linked."""
    main = ('#include <cstdio>\nextern "C" int act(int); extern "C" char linked;\n'
            'int main() { std::printf("%d %d\\n", act(2147483000), int(&linked != nullptr)); }\n')
    for name, body, verdict, output in (("right", "return n - 2147482999;", rf.RIGHT, "1 1\n"),
                                        ("overflow", "return n + 1000;", rf.MEMORY, "")):
        # `new` is no name in C++: this must reach the C compiler.
        tpyc = _stand_in(tmp_path / name, libraries="-Wl,--defsym=linked=0x1000",
                         sources={"main.cpp": main, "act.c": f"int act(int new) {{ int n = new; {body} }}\n"})
        result = _judge(tmp_path / name, MadeUp("", "", "", output, settings=rf.Settings(tpyc=tpyc)))
        assert result.verdict == verdict, result


@_needs_build
@pytest.mark.parametrize("compiler, verdict", [
    ('echo "g++: fatal error: Killed signal terminated program cc1plus" >&2; exit 1', rf.TOOL),
    ('echo "x.cpp:1:1: fatal error: error writing to /tmp/x.s: No space left on device" >&2; exit 1', rf.TOOL),
    ("kill -9 $$", rf.TOOL),
    ('echo "x.cpp:1:1: error: no" >&2; exit 1', rf.NO_BUILD),
    ('echo "x.cpp:1:10: fatal error: x.hpp: No such file or directory" >&2; exit 1', rf.NO_BUILD),
])
def test_a_build_that_was_stopped_is_no_verdict(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                compiler: str, verdict: str) -> None:
    real = conftest.CPP_CONFIG
    (tmp_path / "gcc-made-up").symlink_to(shutil.which(_derive_c_compiler(real.compiler)[0]))
    wrapper = tmp_path / "g++-made-up"
    wrapper.write_text(f'#!/bin/sh\ncase "$*" in *made_up_main.cpp*) {compiler};; esac\n'
                       f'exec {" ".join(real.compiler)} "$@"\n')
    wrapper.chmod(0o755)
    monkeypatch.setattr(conftest, "CPP_CONFIG", dataclasses.replace(real, compiler=[str(wrapper)], ccache=False))
    tpyc = _stand_in(tmp_path, sources={"made_up_main.cpp": _MAIN.format("")})
    result = _judge(tmp_path, MadeUp("", "", "", settings=rf.Settings(tpyc=tpyc)))
    assert result.verdict == verdict, result
    assert result.lasting == (verdict == rf.NO_BUILD)
    assert "cmake" not in result.reason


_ERROR = "main.py:2: error: no\n"
_LONG_WARNING = "main.py:1: warning: a\n  goes on\n"


@pytest.mark.parametrize("name, tpyc, refused, diag, verdict", [
    ("error, exit 0", {"err": _ERROR}, False, "", rf.TOOL),
    ("refusal, exit 0", {"err": _ERROR}, True, _ERROR, rf.TOOL),
    ("refusal, signal", {"err": _ERROR, "code": -9}, True, _ERROR, rf.TOOL),
    ("refusal, exit 2", {"err": _ERROR, "code": 2}, True, _ERROR, rf.TOOL),
    ("no error, exit 1", {"err": "main.py:1: warning: a\n", "code": 1}, True, _ERROR, rf.TOOL),
    ("crash", {"err": "Internal error: gone\n", "code": 1}, True, _ERROR, rf.TOOL),
    ("unknown text", {"err": "something\n"}, False, "", rf.TOOL),
    ("unknown text, refusal", {"err": "something\n" + _ERROR, "code": 1}, True, _ERROR, rf.TOOL),
    ("output", {"out": "something\n"}, False, "", rf.TOOL),
    ("accepted", {}, True, _ERROR, rf.WRONG),
    ("refusal", {"err": _ERROR, "code": 1}, True, _ERROR, rf.RIGHT),
    ("refusal of a program", {"err": _ERROR, "code": 1}, False, "", rf.NO_BUILD),
    ("parse error", {"err": "Parse error: no at line 1\n", "code": 1}, False, "", rf.NO_BUILD),
    ("bare error", {"err": "error: no\n", "code": 1}, False, "", rf.NO_BUILD),
    ("new warning", {"err": "main.py:1: warning: a\n" + _ERROR, "code": 1}, True, _ERROR, rf.DIAGNOSTICS),
    ("known warning", {"err": _LONG_WARNING + _ERROR, "code": 1}, True, _LONG_WARNING + _ERROR, rf.RIGHT),
    ("lost second line", {"err": _ERROR, "code": 1}, True, _ERROR + "  goes on\n", rf.DIAGNOSTICS),
    ("printed once", {"err": _ERROR, "code": 1}, True, _ERROR * 2, rf.DIAGNOSTICS),
    ("another order", {"err": "a.py:1: error: a\n" + _ERROR, "code": 1}, True,
     _ERROR + "a.py:1: error: a\n", rf.RIGHT),
])
def test_what_tpyc_prints(tmp_path: Path, name: str, tpyc: dict, refused: bool, diag: str, verdict: str) -> None:
    result = _judge(tmp_path, MadeUp("", "", "", diag=diag, refused=refused,
                                     settings=rf.Settings(tpyc=_stand_in(tmp_path, **tpyc))))
    assert result.verdict == verdict, result
    assert result.lasting == (verdict != rf.TOOL)
    assert ("tpyc ended with exit status" in result.reason) == (verdict == rf.TOOL)


def _wait_until_dead(pid_file: Path) -> None:
    pid = int(pid_file.read_text())
    deadline = time.monotonic() + 10
    while _alive(pid):
        assert time.monotonic() < deadline, "the child still runs"
        time.sleep(0.05)


def _alive(pid: int) -> bool:
    try:
        return "\nState:\tZ" not in Path(f"/proc/{pid}/status").read_text()
    except OSError:
        return False


def _with_child(pid_file: Path, then: str) -> tuple[str, ...]:
    """A tpyc that starts a child, writes its pid and goes on with `then`."""
    return (sys.executable, "-c",
            "import os, subprocess, sys, time\n"
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'],\n"
            "                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
            f"open({str(pid_file)!r}, 'w').write(str(p.pid))\n{then}\n")


_linux = pytest.mark.skipif(conftest.host_os() != "linux", reason="reads /proc")


@_linux
@pytest.mark.parametrize("then, reason", [("time.sleep(600)", "ran out of time"),
                                          ("sys.exit('Internal error: gone')", "exit status 1")])
def test_no_child_is_left(tmp_path: Path, then: str, reason: str) -> None:
    pid_file = tmp_path / "pid"
    result = _judge(tmp_path, MadeUp("", "", "", settings=rf.Settings(
        tpyc=_with_child(pid_file, then), tool_limit=3)))
    assert result.verdict == rf.TOOL and reason in result.reason, result
    _wait_until_dead(pid_file)


@_needs_build
@pytest.mark.parametrize("name", [
    pytest.param(n, marks=needs_backend) if n in _NOT_YET_COMPILED else n for n in _BUILT])
def test_verdict(tmp_path: Path, name: str) -> None:
    _check(tmp_path, name, _BUILT[name])


@pytest.mark.parametrize("name", _COMPILED_ONLY)
def test_verdict_without_a_build(tmp_path: Path, name: str) -> None:
    _check(tmp_path, name, _COMPILED_ONLY[name])


def test_digest_covers_the_sources_and_what_is_expected(tmp_path: Path) -> None:
    made = MadeUp(rf.RIGHT, "", 'print("one")\n', "one\n")
    test = _write(tmp_path, "digest", made)
    hashed = b"expected/diag.txt\0\0expected/output.txt\0one\n\0src/main.py\0print(\"one\")\n\0"
    assert test.digest == hashlib.sha256(hashed).hexdigest()[:16]
    assert rf.changed_tests([test]) == []
    (test.case_dir / "expected" / "mir.txt").write_text("not part of it\n")
    assert rf.changed_tests([test]) == []
    (test.case_dir / "src" / "input.txt").write_text("1\n")
    assert rf.changed_tests([test]) == [test.name]


def _count(monkeypatch: pytest.MonkeyPatch, result: rf.Result) -> list[str]:
    judged: list[str] = []

    def judge(test: rf.FrozenTest, settings: rf.Settings, work: Path) -> rf.Result:
        judged.append(test.name)
        return dataclasses.replace(result)

    monkeypatch.setattr(rf, "judge", judge)
    return judged


_ONE = MadeUp(rf.RIGHT, "", 'print("one")\n', "one\n")


def test_finished_verdicts_are_kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    judged = _count(monkeypatch, rf.Result(rf.WRONG, "output differs", "-a\n+b"))
    first, second = _write(tmp_path, "first", _ONE), _write(tmp_path, "second", _ONE)
    settings = rf.Settings()
    before = rf.verdict(first, settings)
    after = [rf.verdict(t, settings) for t in (first, second)]
    assert judged == [first.name, second.name]
    assert after[0] == before
    # --keep is asked for its directory, so the program is judged again.
    rf.verdict(first, settings, tmp_path / "kept")
    assert judged[2:] == [first.name] and len(list((tmp_path / "kept").iterdir())) == 1


@pytest.mark.parametrize("text", ["", "{", "[]", '{"verdict": "right", "other": 1}', "\udcff"])
def test_an_unreadable_verdict_is_judged_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    judged = _count(monkeypatch, rf.Result(rf.WRONG))
    test = _write(tmp_path, "test", _ONE)
    path = rf.cache_file(test, rf.Settings())
    path.parent.mkdir(parents=True)
    path.write_bytes(text.encode(errors="surrogateescape"))
    assert rf.verdict(test, rf.Settings()).verdict == rf.WRONG
    assert judged == [test.name]


def test_a_cache_that_cannot_be_written_loses_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _count(monkeypatch, rf.Result(rf.RIGHT))
    (tmp_path / "cache").write_text("a file, not a directory")
    assert rf.verdict(_write(tmp_path, "test", _ONE), rf.Settings()).verdict == rf.RIGHT


def test_a_full_disk_leaves_no_verdict_behind(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _count(monkeypatch, rf.Result(rf.WRONG))
    monkeypatch.setattr(rf, "SPARE_DISK_BYTES", 1 << 80)
    test = _write(tmp_path, "test", _ONE)
    assert not rf.verdict(test, rf.Settings()).lasting
    assert not rf.cache_file(test, rf.Settings()).exists()


def test_a_failure_in_one_test_leaves_the_others(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def judge(test: rf.FrozenTest, settings: rf.Settings, work: Path) -> rf.Result:
        if test.name.endswith("first"):
            raise OSError("no more files")
        return rf.Result(rf.RIGHT)

    monkeypatch.setattr(rf, "judge", judge)
    tests = [_write(tmp_path, name, _ONE) for name in ("first", "second")]
    results, complete = rf.judge_all(tests, rf.Settings(), 1, None)
    assert complete
    assert [results[t.name].verdict for t in tests] == [rf.TOOL, rf.RIGHT]


@pytest.mark.parametrize("name", [
    "tpyc/parse/x.py", "tpyc/facts/x.txt", "packages/tpy_cpp/src/x.py", "lib/tpy/x.py", "runtime/cpp/include/x.hpp",
    "runtime/cpp/src/x.cpp", "runtime/cpp/third_party/x.c", "tests/conftest.py", "scripts/new_thir/run_frozen.py",
    "uv.lock"])
def test_the_key_follows_every_source(tmp_path: Path, name: str) -> None:
    def key(root: str, text: str) -> str:
        path = tmp_path / root / name
        path.parent.mkdir(parents=True)
        path.write_text(text)
        (path.parent / "__pycache__").mkdir()
        (path.parent / "__pycache__" / "x.pyc").write_text(root)
        return rf.cache_key(test, rf.Settings(), tmp_path / root)

    test = _write(tmp_path, "test", _ONE)
    assert key("a", "one") == key("b", "one") != key("c", "two")


def test_the_key_follows_every_other_input(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    test, settings = _write(tmp_path, "test", _ONE), rf.Settings()
    keys = [rf.cache_key(test, settings)]
    assert keys == [rf.cache_key(test, settings)]
    for change in ({"name": "other"}, {"refused": True}, {"digest": "0"}, {"status": 1}, {"stderr": "x"}):
        keys.append(rf.cache_key(dataclasses.replace(test, **change), settings))
    for limit in ({"tool_limit": 1}, {"run_limit": 1}, {"tpyc": ("other",)}):
        keys.append(rf.cache_key(test, dataclasses.replace(settings, **limit)))
    (test.case_dir / "options.json").write_text('{"default_int": "int64"}')
    keys.append(rf.cache_key(test, settings))
    with monkeypatch.context() as m:
        m.setattr(rf, "SANITIZE_FLAGS", ("-O0",))
        keys.append(rf.cache_key(test, settings))
    with monkeypatch.context() as m:
        m.setattr(rf, "SANITIZER_OPTIONS", {})
        keys.append(rf.cache_key(test, settings))

    # A tool replaced at the same path is another tool.
    tools = tmp_path / "tools"
    tools.mkdir()
    for tool in ("g++-x", "gcc-x", "cmake"):
        (tools / tool).write_text("#!/bin/sh\n")
        (tools / tool).chmod(0o755)
    config = dataclasses.replace(conftest.CPP_CONFIG, compiler=[str(tools / "g++-x")])
    monkeypatch.setattr(conftest, "CPP_CONFIG", config)
    monkeypatch.setenv("PATH", f"{tools}:{os.environ['PATH']}")
    keys.append(rf.cache_key(test, settings))
    for tool in ("g++-x", "gcc-x", "cmake"):
        (tools / tool).write_text("#!/bin/sh\n# another one\n")
        keys.append(rf.cache_key(test, settings))
    monkeypatch.setenv("HOME", "/another/home")
    keys.append(rf.cache_key(test, settings))
    assert len(set(keys)) == len(keys)


def test_tools_and_programs_see_no_build_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("CXXFLAGS", "CPATH", "MAKEFLAGS", "CMAKE_BUILD_PARALLEL_LEVEL", "CMAKE_GENERATOR"):
        monkeypatch.setenv(name, "x")
    assert not {"CXXFLAGS", "CPATH", "MAKEFLAGS", "CMAKE_BUILD_PARALLEL_LEVEL", "CMAKE_GENERATOR"} & set(rf.tool_env())


@_linux
@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
def test_an_interrupt_ends_what_runs_and_keeps_what_is_finished(tmp_path: Path, signum: int) -> None:
    pid_file, finished = tmp_path / "pid", tmp_path / "finished"
    error = "main.py:2: error: no\n"
    # The first test is refused; the second one interrupts the runner, twice
    # as `uv run` can, and would then go on for ten minutes.
    tpyc = _with_child(pid_file,
                       f"if not os.path.exists({str(finished)!r}):\n"
                       f"    open({str(finished)!r}, 'w').close()\n"
                       f"    sys.stderr.write({error!r}); sys.exit(1)\n"
                       f"os.kill({os.getpid()}, {int(signum)}); os.kill({os.getpid()}, {int(signum)})\n"
                       "time.sleep(600)")
    settings = rf.Settings(tpyc=tpyc, tool_limit=40)
    made = MadeUp("", "", "", diag=error, refused=True)
    tests = [_write(tmp_path, name, made) for name in ("first", "second", "third")]
    handlers = [signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)]
    started = time.monotonic()
    results, complete = rf.judge_all(tests, settings, 1, None)
    assert time.monotonic() - started < 40
    assert not complete
    assert {name: r.verdict for name, r in results.items()} == {tests[0].name: rf.RIGHT}
    assert [rf.cache_file(t, settings).exists() for t in tests] == [True, False, False]
    assert [signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)] == handlers
    _wait_until_dead(pid_file)


def _cli(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(_SCRIPT), "--checkpoint", str(tmp_path / "list.json"), "--today",
         str(tmp_path / "today.json"), "--cases", str(tmp_path / "cases"), *args],
        capture_output=True, text=True, timeout=600)


def _list(tmp_path: Path, runs: list[rf.FrozenTest], refused: list[rf.FrozenTest]) -> None:
    (tmp_path / "list.json").write_text(json.dumps(
        {"runs": {t.name: t.digest for t in runs}, "refused": {t.name: t.digest for t in refused}}))


def test_command_line(tmp_path: Path) -> None:
    # Refused, and the test does not expect it: no build needed.
    run = _write(tmp_path / "cases", "refused_program", _BUILT["refused_program"])
    tests = [_write(tmp_path / "cases", name, _COMPILED_ONLY[name]) for name in ("error_right", "error_other_line")]
    _list(tmp_path, [run], tests)
    out = tmp_path / "results.json"

    everything = _cli(tmp_path, "--results", str(out))
    assert everything.returncode == 1, everything.stderr
    assert "DIAGNOSTICS DIFFER  made_up/error_other_line: refused with another error" in everything.stdout
    assert everything.stdout.endswith("runs: 1 does not build\nrefused: 1 right, 1 diagnostics differ\n")
    listed = json.loads(out.read_text())["tests"]
    assert {name: (r["kind"], r["verdict"]) for name, r in listed.items()} == {
        "made_up/refused_program": ("runs", rf.NO_BUILD),
        "made_up/error_right": ("refused", rf.RIGHT), "made_up/error_other_line": ("refused", rf.DIAGNOSTICS)}

    assert _cli(tmp_path, "-k", "error_right").returncode == 0
    assert _cli(tmp_path, "-k", "no_such_test").returncode == 2
    assert _cli(tmp_path, "-j", "0").returncode == 2
    inside = _cli(tmp_path, "--results", str(_REPO / "results.json"))
    assert inside.returncode == 2 and "inside the repository" in inside.stderr

    (tests[0].case_dir / "src" / "main.py").write_text("print(1)\n")
    changed = _cli(tmp_path)
    assert changed.returncode == 2
    assert "made_up/error_right" in changed.stderr and not changed.stdout


def test_an_interrupted_command_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                        capsys: pytest.CaptureFixture[str]) -> None:
    tests = [_write(tmp_path / "cases", name, _COMPILED_ONLY["error_right"]) for name in ("first", "second")]
    _list(tmp_path, [], tests)
    monkeypatch.setattr(rf, "judge_all", lambda *args: ({tests[0].name: rf.Result(rf.RIGHT)}, False))
    out = tmp_path / "results.json"
    args = ["--checkpoint", str(tmp_path / "list.json"), "--cases", str(tmp_path / "cases")]
    assert rf.main([*args, "--results", str(out)]) == 130
    assert "interrupted: 1 of 2 tests have a verdict" in capsys.readouterr().out
    assert list(json.loads(out.read_text())["tests"]) == [tests[0].name]
    assert rf.main([*args, "--today", str(tmp_path / "new.json"), "--write-today"]) == 130
    assert not (tmp_path / "new.json").exists()


@_needs_build
@needs_backend
def test_todays_ends_are_recorded_once_and_compared(tmp_path: Path) -> None:
    def program(name: str, body: str, **made: object) -> rf.FrozenTest:
        case = MadeUp("", "", f"{_IMPORTS_SYS}def main() -> None:\n    {body}\nmain()\n", **made)
        return _write(tmp_path / "cases", name, case)

    panic = "TurboPython panic: uncaught tpy::ValueError: two\n"
    tests = [program("plain", 'print("one")', output="one\n"),
             program("panic_two", 'raise ValueError("two")', panic=panic),
             program("notes", 'print("note", file=sys.stderr)'),
             # Neither is an expectation: the tests say otherwise.
             program("breaks", 'raise ValueError("two")'),
             program("panic_not", 'print("one")', output="one\n", panic=panic)]
    _list(tmp_path, tests, [])
    first = _cli(tmp_path, "--write-today")
    assert first.returncode == 1, first.stderr
    assert "runs: 1 right, 4 wrong" in first.stdout, first.stdout
    assert [line for line in first.stdout.splitlines() if line.startswith("not recorded")] == [
        "not recorded: made_up/breaks", "not recorded: made_up/panic_not"]
    assert json.loads((tmp_path / "today.json").read_text())["tests"] == {
        "made_up/panic_two": {"status": 1}, "made_up/notes": {"stderr": "note\n"}}
    assert "runs: 3 right, 2 wrong" in _cli(tmp_path).stdout
    assert _cli(tmp_path, "--write-today", "-k", "plain").returncode == 2


def test_the_command_needs_no_import_path(tmp_path: Path) -> None:
    """The checkout holds two conftest.py."""
    code = f"import sys; sys.path[:] = [p for p in sys.path if not p.startswith({str(_REPO)!r}) or '.venv' in p]; " \
           f"sys.argv = ['x', '--help']; import runpy; runpy.run_path({str(_SCRIPT)!r}, run_name='__main__')"
    ran = subprocess.run([sys.executable, "-S", "-c", "import site; site.addsitepackages = None; " + code],
                         env={**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if "site-packages" in p)},
                         cwd=tmp_path, capture_output=True, text=True)
    assert ran.returncode == 0, ran.stderr
