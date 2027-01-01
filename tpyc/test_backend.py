"""Every way into the backend -- `tpyc`, `tpy`, the REPL, an extension build, the
IR dumps. A program it cannot compile yet stops there with ordinary errors at
source lines, and leaves nothing behind."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from tpy_lower import NotSupported, Refused
from tpy_thir import FuncId, Problem

from . import backend, cli, get_lib_dir
from .compilation_context import activate_compiler
from .compiler import Compiler
from .cpp_names import module_init_cpp_name
from .repl import REPLSession
from .sema.name_alloc import NameAllocator
from .testing import is_refusal
from .toolchain import CppCompilerConfig

_SMALL_LIBRARY = Path(__file__).parents[1] / "tests" / "new_thir" / "lib"

_PROG = """\
import math

LIMIT = 2


def twice(n: int) -> int:
    return n << 1


[twice(LIMIT)]
"""
_REFUSED = [
    "prog.py:7: error: compiling the operator << is not supported yet",
    "prog.py:10: error: compiling a list is not supported yet"]

_WORKS = """\
from tpy import int32


def twice(n: int32) -> int32:
    return 2 * n


twice(3)
"""

_TWICE = _WORKS.removesuffix("twice(3)\n")

_EXT = """\
'''What
__tpy__ says is at the line of the settings, not at this one.
'''

__tpy__ = {"mod": "ext"}
from tpy import int32
from tpy.extern import export


@export
def twice(n: int32) -> int32:
    return 2 * n
"""

_NO_EXTENSION = "error: compiling an extension module is not supported yet"


@pytest.fixture
def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture):
    """`run("tpyc", *argv)` in a fresh directory: the exit status and the
    output. The C++ compiler does not exist, so nothing can be built."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "_resolve_cpp_config",
                        lambda args: CppCompilerConfig(compiler=[str(tmp_path / "no-cxx")]))

    def call(program: str, *argv: str) -> tuple[int, str, str]:
        monkeypatch.setattr(sys, "argv", [program, *argv])
        rc = cli.main_tpyc() if program == "tpyc" else cli.main_tpy()
        captured = capsys.readouterr()
        return rc, captured.out, captured.err
    return call


def _files(tmp_path: Path) -> list[str]:
    return sorted(p.name for p in tmp_path.rglob("*") if p.is_file())


@pytest.mark.parametrize("argv", [
    ("tpyc", "prog.py"),
    ("tpyc", "prog.py", "-o", "out"),
    ("tpyc", "prog.py", "--dump-code"),
    ("tpyc", "prog.py", "--build"),
    ("tpy", "prog.py"),
], ids=["emit", "emit_to", "dump_code", "build", "run"])
def test_a_program_stops_with_all_that_is_not_supported(argv, run, tmp_path) -> None:
    (tmp_path / "prog.py").write_text(_PROG)
    rc, out, err = run(*argv)
    assert rc == 1
    assert out == ""
    assert [line for line in err.splitlines() if "error" in line] == _REFUSED
    assert "Traceback" not in err
    # No C++, no binary, and no build-cache manifest a rerun could hit.
    assert _files(tmp_path) == ["prog.py"]


@pytest.mark.parametrize("argv", [("--build",), ("-o", "out")], ids=["build", "emit"])
def test_an_extension_stops_at_its_settings(argv, run, tmp_path) -> None:
    (tmp_path / "ext.py").write_text(_EXT)
    rc, out, err = run("tpyc", "ext.py", *argv)
    assert (rc, out) == (1, "")
    [error] = [line for line in err.splitlines() if "error" in line]
    assert error == f"ext.py:5: {_NO_EXTENSION}"
    assert "Traceback" not in err
    assert _files(tmp_path) == ["ext.py"]


def test_a_program_is_written(run, tmp_path) -> None:
    (tmp_path / "prog.py").write_text(_WORKS)
    rc, _out, err = run("tpyc", "prog.py", "-o", "out")
    assert (rc, "error" in err) == (0, False), err
    # Of the library nothing is reached, so nothing of it is written.
    written = {p.relative_to(tmp_path / "out").as_posix() for p in (tmp_path / "out").rglob("*")}
    assert {"src/prog.cpp", "include/prog.hpp"} <= written
    assert not [f for f in written if "tpystd" in f]
    rc, out, _err = run("tpyc", "prog.py", "--dump-code")
    assert rc == 0 and "int32_t twice(int32_t n) {" in out and "int main(" in out
    rc, out, _err = run("tpyc", "prog.py", "--dump-code", "--no-main")
    assert rc == 0 and "int __tpy_main(" in out and "int main(" not in out


def test_the_source_stands_in_the_cpp(run, tmp_path) -> None:
    (tmp_path / "prog.py").write_text(_WORKS)
    rc, out, err = run("tpyc", "prog.py", "--dump-code", "--emit-source")
    assert rc == 0 and "//     return 2 * n\nint32_t twice(int32_t n) {\n    return" in re.sub(
        r"// \d+: ?", "// ", out), (out, err)
    assert "// 5:     return 2 * n\n" in out and "// 8: twice(3)\nvoid __tpy_init() {\n" in out


def test_the_source_stands_there_without_numbers_too(tmp_path) -> None:
    (tmp_path / "prog.py").write_text(_WORKS)
    compiler = Compiler(tmp_path / "prog.py", lib_dirs=[get_lib_dir() / "tpy"])
    modules = compiler.compile()
    with activate_compiler(compiler):
        [m] = backend.emit(modules, backend.CodeGenOptions(True, False), glue=False).modules
    assert "//     return 2 * n\nint32_t twice(int32_t n) {\n    return ::tpy::mul_check" \
        in m.sources.cpp


def _printed(source: str, tmp_path: Path) -> str:
    """The C++ of a program, without the names of its module."""
    (tmp_path / "prog.py").write_text("from tpy import int32, readonly\n" + source)
    compiler = Compiler(tmp_path / "prog.py", default_int="int32",
                        lib_dirs=[_SMALL_LIBRARY])
    modules = compiler.compile()
    with activate_compiler(compiler):
        [m] = backend.emit(modules, backend.CodeGenOptions(), glue=False).modules
    return m.sources.cpp.replace("::tpyapp::prog::", "")


def test_a_chain_of_comparisons_is_as_if_its_steps_were_written(tmp_path) -> None:
    """What stands on the left is one of them, so an `elif` stays one."""
    code = _printed("""\
def say(n: int32) -> int32:
    return n
def f(x: int32) -> bool:
    z = say(1) < say(2) < say(3)
    if say(1) < x < 9:
        return z
    elif x + 1 < say(5) < 9:
        return True
    while 1 < say(2) < 3 < say(4) < 5:
        x += 1
    return x < say(6) < 7
""", tmp_path)
    assert code[code.index("    bool z"):code.index("void __tpy_init")] == """\
    bool z = ({ int32_t _h0 = say(1); int32_t _h1 = say(2); _h0 < _h1 && _h1 < say(3); });
    if (say(1) < x && x < 9) {
        return z;
    } else if (({ int32_t _h2 = ::tpy::add_check<int32_t>(x, 1); int32_t _h3 = say(5); \
_h2 < _h3 && _h3 < 9; })) {
        return true;
    }
    while (({ int32_t _h4 = say(2); 1 < _h4 && (_h4 < 3 && \
({ int32_t _h5 = say(4); 3 < _h5 && _h5 < 5; })); })) {
        x = ::tpy::add_check<int32_t>(x, 1);
    }
    {
        int32_t _h6 = say(6);
        return x < _h6 && _h6 < 7;
    }
}

"""


_DEEP = {
    "sum": lambda n: f"def f(n: int32) -> int32:\n    return {' + '.join(['n'] * n)}\n",
    "calls": lambda n: "def f(n: int32) -> int32:\n    return " + "f(" * n + "n" + ")" * n + "\n",
    "elif": lambda n: ("def f(n: int32) -> int32:\n    if n < 0:\n        return 0\n" + "".join(
        f"    elif n < {k}:\n        return {k}\n" for k in range(n)) + "    return n\n"),
    "chain": lambda n: ("def g(n: int32) -> int32:\n    return n\n"
                        f"def f(n: int32) -> bool:\n    return {' <= '.join(['g(n)'] * n)}\n"),
}


@pytest.mark.parametrize("shape", _DEEP)
def test_what_the_front_end_can_follow_is_compiled(shape: str, tmp_path) -> None:
    def analyzed(n: int) -> tuple[Compiler, list]:
        (tmp_path / "prog.py").write_text("from tpy import int32\n" + _DEEP[shape](n))
        compiler = Compiler(tmp_path / "prog.py", lib_dirs=[_SMALL_LIBRARY])
        return compiler, compiler.compile()

    # The largest it takes; a chain is flat there, however long.
    takes, fails = 20, 500
    while fails - takes > 5:
        n = (takes + fails) // 2
        try:
            analyzed(n)
            takes = n
        except (RecursionError, SyntaxError):
            fails = n
    compiler, modules = analyzed(takes)
    limit = sys.getrecursionlimit()
    with activate_compiler(compiler):
        [m] = backend.emit(modules, backend.CodeGenOptions(), glue=False).modules
        assert " f(int32_t n) {" in m.sources.cpp
        for ir in backend.Dump:
            assert backend.dump(modules, ir)
    assert sys.getrecursionlimit() == limit


def test_a_program_that_is_too_deep_is_an_error(tmp_path) -> None:
    """The process goes on, whatever the depth."""
    chain = _DEEP["chain"](8000).replace("g(n)", "n")
    (tmp_path / "prog.py").write_text("from tpy import int32\n" + chain)
    done = subprocess.run([sys.executable, "-c", "from tpyc.cli import main_tpyc; "
                           "raise SystemExit(main_tpyc())", "prog.py", "--dump-thir",
                           "--no-stdlib", "-L", str(_SMALL_LIBRARY)],
                          cwd=tmp_path, capture_output=True, text=True)
    assert done.returncode == 1 and "maximum recursion depth exceeded" in done.stderr


def test_a_module_stands_in_the_namespace_it_names(run, tmp_path) -> None:
    (tmp_path / "part.py").write_text('__tpy__ = {"cpp_namespace": "mine::part"}\n' + _TWICE)
    (tmp_path / "prog.py").write_text("from part import twice\ntwice(3)\n")
    rc, out, err = run("tpyc", "prog.py", "--dump-code")
    assert rc == 0 and "namespace mine::part {" in out and "::mine::part::twice(3);" in out, err


def test_the_code_of_a_module_is_called_as_the_glue_calls_it(run, tmp_path) -> None:
    (tmp_path / "prog.py").write_text(_WORKS)
    rc, out, _err = run("tpyc", "prog.py", "--dump-code")
    assert rc == 0 and f"    {module_init_cpp_name('prog')}();\n" in out


def test_settings_that_name_a_header_are_an_error(run, tmp_path) -> None:
    (tmp_path / "prog.py").write_text('"""Text."""\n__tpy__ = {"includes": ["a.h"]}\n')
    rc, _out, err = run("tpyc", "prog.py")
    assert rc == 1 and _files(tmp_path) == ["prog.py"]
    assert "prog.py:2: error: compiling a C++ header to include is not supported yet" in err


def test_settings_of_another_language_have_no_line() -> None:
    m = SimpleNamespace(ast=SimpleNamespace(source_lines=["program Hello;", "begin", "end."]))
    assert backend._settings_line(m) is None


@pytest.mark.parametrize("source, line, what", [
    ("import math\n\ntype A = int | str\n", 3, "a type alias"),
    ("from typing import Protocol\n\nclass P(Protocol):\n    def f(self) -> int: ...\n", 3,
     "a protocol"),
    ("from enum import Enum\n\nclass E(Enum):\n    A = 1\n", 3, "an enum"),
    ("import part\n", 1, "an import of part, a module with code of its own,"),
], ids=["alias", "protocol", "enum", "import"])
def test_what_no_function_holds_is_refused_too(source, line, what, run, tmp_path) -> None:
    (tmp_path / "part.py").write_text("print(1)\n")
    (tmp_path / "prog.py").write_text(source)
    rc, _out, err = run("tpyc", "prog.py")
    assert rc == 1
    assert [x for x in err.splitlines() if "error" in x] == [
        f"prog.py:{line}: error: compiling {what} is not supported yet"]




@pytest.mark.parametrize("source, errors", [
    ("class std:\n    def __init__(self) -> None:\n        pass\nstd()\n",
     ["2: a class with the name std"]),
    ("class P:\n    n: int32\n    P: int32\n    def __init__(self) -> None:\n        self.n = 1\n"
     "        self.P = 1\n    def n(self) -> None:\n        pass\n",
     ["4: a field with the name of its class", "8: a method with the name of a field"]),
    ("from typing import ClassVar\nclass P:\n    P: ClassVar[int32] = 4\n",
     ["4: a variable of a class with the name of the class"]),
    ("class P:\n    def __init__(self, o: 'P') -> None:\n        pass\n"
     "    @readonly\n    def P(self) -> None:\n        pass\n",
     ["3: a constructor that takes only an object of its own class",
      "6: a method with the name of its class"]),
], ids=["class", "members", "variable", "constructor"])
def test_what_of_a_class_is_not_supported_is_told_at_its_line(source, errors, tmp_path) -> None:
    with pytest.raises(backend.NotSupportedError) as e:
        _printed(source, tmp_path)
    assert e.value.format("prog.py").splitlines() == [
        "prog.py:{}: error: compiling {} is not supported yet".format(*x.split(": ")) for x in errors]


def test_an_error_of_another_module_names_its_file(run, tmp_path) -> None:
    (tmp_path / "part.py").write_text("def f() -> None:\n    x = [1]\n")
    (tmp_path / "prog.py").write_text("from part import f\nf()\n")
    rc, _out, err = run("tpyc", "prog.py")
    assert rc == 1
    assert "part.py:2: error: compiling a list is not supported yet" in err.splitlines()


@pytest.mark.parametrize("line, refusal", [
    ("prog.py:3: error: compiling a class is not supported yet\n", True),
    ("/a b/prog.py: error: compiling a class is not supported yet", True),
    ("error: compiling a class is not supported yet", True),
    ("/a: b/prog.py:3: error: compiling a class is not supported yet", True),
    ("prog.py:3: error: a class is not supported yet", False),
    ("prog.py:3: error: compiling a class is not supported yet, says 'x'", False),
    ("prog.py:3: error: in 'x: error: compiling a class is not supported yet", False),
    ("prog.py:3: warning: error: compiling a class is not supported yet", False),
])
def test_an_error_of_the_backend_is_told_by_how_it_starts(line, refusal) -> None:
    assert is_refusal(line) == refusal


def test_what_the_checker_finds_is_an_internal_error(run, tmp_path, monkeypatch) -> None:
    problem = Problem("declared", "made up", FuncId("__main__", None, "twice"), 1, 5)
    monkeypatch.setattr(backend, "check", lambda program: (problem,))
    (tmp_path / "prog.py").write_text(_WORKS)
    for argv in (["-o", "out"], ["--dump-thir"]):
        rc, _out, err = run("tpyc", "prog.py", *argv)
        [error] = [x for x in err.splitlines() if "error" in x]
        assert rc == 1 and error == "prog.py:5: error: internal: made up (declared)"
    assert _files(tmp_path) == ["prog.py"]


@pytest.mark.parametrize("program, whole", [
    # The folder of the program holds both libraries.
    ("prog.py", {"prog", "part"}), ("libs/prog.py", {"prog"}),
])
def test_all_is_the_users_but_what_a_library_has(program, whole, tmp_path) -> None:
    """A folder given by `-L` is a library. The program itself may stand in one."""
    shutil.copytree(_SMALL_LIBRARY, tmp_path / "std")
    (tmp_path / "libs").mkdir()
    (tmp_path / "part.py").write_text("")
    (tmp_path / "libs" / "extra.py").write_text("")
    (tmp_path / program).write_text("import extra\n" + "import part\n" * ("part" in whole))
    compiler = Compiler(tmp_path / program, lib_dirs=[tmp_path / "libs", tmp_path / "std"])
    modules = compiler.compile()
    with activate_compiler(compiler):
        assert {m.name for m in modules if backend.is_users(m)} == whole
    assert {"extra", "tpy"} <= {m.name for m in modules}


def test_a_module_is_found_once_for_all_errors(monkeypatch) -> None:
    """Not among all modules for each error."""
    asked = []
    monkeypatch.setattr(backend, "module_name", lambda m: asked.append(m) or m.name)
    modules = [SimpleNamespace(name=f"m{k}", is_entry_point=k == 0, path=Path(f"m{k}.py"),
                               ast=SimpleNamespace(directives=SimpleNamespace(ext_module=False)),
                               analyzer=SimpleNamespace(name_allocator=NameAllocator()))
               for k in range(50)]

    def refuse(_modules, _is_users):
        raise Refused((m.name, NotSupported(k, "this")) for m in modules for k in range(1, 20))

    monkeypatch.setattr(backend, "lower", refuse)
    with pytest.raises(backend.NotSupportedError) as e:
        backend.emit(modules, backend.CodeGenOptions(), glue=False)
    assert len(e.value.errors) == 50 * 19 and len(asked) <= 2 * 50


def test_a_program_without_an_entry_module_is_an_internal_error() -> None:
    with pytest.raises(RuntimeError, match="without an entry module: no modules"):
        backend.emit([], backend.CodeGenOptions(), glue=False)


def test_the_frontends_own_error_comes_first(run, tmp_path) -> None:
    (tmp_path / "prog.py").write_text("x: int = 'no'\n")
    rc, _out, err = run("tpyc", "prog.py")
    assert rc == 1
    assert "prog.py:1: error:" in err and "compiling" not in err


@pytest.mark.parametrize("ir, shown", [("thir", "fn twice(n: i32) -> i32"),
                                       ("mir", "body twice")])
def test_a_dump_is_the_text_of_the_ir(ir, shown, run, tmp_path) -> None:
    (tmp_path / "prog.py").write_text(_WORKS)
    rc, out, _err = run("tpyc", "prog.py", f"--dump-{ir}")
    assert rc == 0 and shown in out
    (tmp_path / "prog.py").write_text(_PROG)
    rc, out, err = run("tpyc", "prog.py", f"--dump-{ir}")
    assert (rc, out) == (1, "")
    assert [x for x in err.splitlines() if "error" in x] == _REFUSED


@pytest.mark.parametrize("other", ["--build", "--exec", "--dump-code", "--dump-thir"])
def test_a_dump_is_the_only_action(other, run, capsys) -> None:
    with pytest.raises(SystemExit) as error:
        run("tpyc", "--dump-mir", other, "-c", "pass")
    assert error.value.code == 2
    assert "--dump-mir cannot be combined" in capsys.readouterr().err


def test_the_repl_reports_the_input_and_goes_on() -> None:
    session = REPLSession(lib_dirs=[get_lib_dir() / "tpy"])
    for source in ("x = {1}\n", "y = [1]\n"):
        success, output = session._try_compile_and_run(source, maybe_auto_print=False)
        assert not success
        errors = [line for line in output.splitlines() if "error" in line]
        assert errors and all(e.startswith("repl:1: ") and is_refusal(e) for e in errors)
        assert "Traceback" not in output
    assert not list(session.temp_dir.rglob("*.?pp"))
