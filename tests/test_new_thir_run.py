"""Beside the cases of tests/cases/new_thir, which run on the minimal library: the same
programs on the real one, what the pipeline cannot do yet (an error at its line, never
other C++), and what needs a file name, a C++ compiler or a build of its own."""

import itertools
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from conftest import exec_is_cross
from test_new_thir_lib import copy_with_testlib
from tpyc.cpp_names import escape_cpp_name
from tpyc.layers import PACKAGES
from tpyc.testing import is_refusal
from tpyc.toolchain import (
    CompilerNotFoundError, CppCompilerConfig, ToolchainUnsupportedError,
)

_HERE = Path(__file__).resolve().parent / "new_thir"
_LIB = _HERE / "lib"
_REPO = _HERE.parents[1]
_CASES = sorted(p.parent for p in (_HERE.parent / "cases" / "new_thir").glob("*/src"))


def _run(argv: list[str], cwd: Path, **env: str) -> subprocess.CompletedProcess:
    # A program that never ends fails its test instead of holding up the whole session.
    return subprocess.run(argv, cwd=cwd, env={**os.environ, **env}, capture_output=True, text=True,
                          timeout=300)


Tpy = Callable[..., subprocess.CompletedProcess]


@pytest.fixture
def tpy(tmp_path: Path, pytestconfig: pytest.Config) -> Tpy:
    """Runs `tpy` in the test's own directory, with the C++ compiler of the session."""
    if exec_is_cross() or any(map(pytestconfig.getoption, ("--build-only", "--no-exec"))):
        pytest.skip("needs a binary that runs here")

    def run(*argv: str, **env: str) -> subprocess.CompletedProcess:
        return _run([sys.executable, "-P", "-c", "import sys; from tpyc.cli import main_tpy; "
                     "sys.exit(main_tpy())", "--cxx", pytestconfig.getoption("--cxx"), *argv],
                    tmp_path, **env)
    return run


def _on(library: str, tmp_path: Path) -> list[str]:
    if library == "minimal":
        return ["--no-stdlib", "-L", str(_LIB)]
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "testlib.py").write_text((_LIB / "testlib.py").read_text())
    return ["-L", str(tmp_path / "lib")]


@pytest.mark.parametrize("case", _CASES, ids=lambda c: c.name)
def test_a_case_is_right_on_the_real_library(case: Path, tpy: Tpy, tmp_path: Path) -> None:
    copy_with_testlib(case, tmp_path)
    done = tpy(*_on("real", tmp_path), "main.py")
    assert done.stdout == (case / "expected" / "output.txt").read_text(), done.stderr
    if case.name.startswith("panic_"):
        assert done.returncode != 0
        assert (case / "expected" / "panic.txt").read_text().strip() in done.stderr
    else:
        assert done.returncode == 0, done.stderr


def test_a_changed_file_of_a_package_builds_anew(tpy: Tpy, tmp_path: Path) -> None:
    packages = tmp_path / "packages"
    for name in PACKAGES:
        shutil.copytree(_REPO / "packages" / name / name, packages / name)
    (tmp_path / "prog.py").write_text(_HEAD + "print(1)\n")
    options = _on("minimal", tmp_path)

    def builds(*first: Path) -> bool:
        done = tpy(*options, "-v", "prog.py", PYTHONPATH=":".join(map(str, (*first, packages))))
        assert done.returncode == 0 and done.stdout == "1\n", done.stderr
        return "analyzed" in done.stderr

    assert builds() and not builds()
    with (packages / "tpy_cpp" / "bodies.py").open("a") as f:
        f.write("# another\n")
    assert builds() and not builds()
    (packages / "tpy_mir" / "more.py").write_text("")
    assert builds()
    # The same package from another place.
    shutil.copytree(packages / "tpy_cpp", tmp_path / "other" / "tpy_cpp")
    assert builds(tmp_path / "other") and not builds(tmp_path / "other")


_HEAD = "from tpy import *\n"


def _errors(source: str, tpy: Tpy, tmp_path: Path) -> list[str]:
    """Of a program on the minimal library, with the line in the source."""
    (tmp_path / "prog.py").write_text(_HEAD + source)
    done = tpy(*_on("minimal", tmp_path), "prog.py")
    assert done.returncode == 1 and done.stdout == "", (done.stdout, done.stderr)
    errors = [e for e in done.stderr.splitlines() if "error: " in e]
    lines = [e.split(":", 2) for e in errors]
    assert all(is_refusal(e) for e in errors) or "internal: " in errors[0], done.stderr
    return [f"{int(line) - 1}:{text.removeprefix(' error: compiling ')}".removesuffix(
        " is not supported yet") for _file, line, text in lines]


@pytest.mark.parametrize("source, errors", [
    ("class A:\n    pass\nclass B(A):\n    pass\n", ["3:a class with a base class"]),
    ("def f(a: int32) -> int32:\n    return a if a > 1 else 2\nf(1)\n", ["2:`a if c else b`"]),
    ("def f(a: int32) -> None:\n    while a > 1:\n        a -= 1\n    else:\n        a = 1\n",
     ["2:a `while` with `else`"]),
    ("def f(a: int32) -> None:\n    for i in range(a):\n        print(i)\n    else:\n"
     "        a = 1\n", ["2:a `for` with `else`"]),
    ("def f(a: int32) -> None:\n    if a:\n        print(1)\n",
     ["2:the truth of anything but a bool"]),
    ("def f(a: int32, b: bool) -> bool:\n    return a == b\n",
     ["2:a conversion from one type to another"]),
    ("def f[T](a: T) -> None:\n    pass\n", ["1:a generic function"]),
    # Everything the program has of it, not the first only.
    ("def f(a: int32) -> int32:\n    if a:\n        a = 1\n    return a if a > 1 else 2\n",
     ["2:the truth of anything but a bool", "4:`a if c else b`"]),
], ids=["class", "if_expr", "while_else", "for_else", "truth", "mixed", "generic", "two"])
def test_out_of_scope_is_an_error_at_its_line(source: str, errors: list[str],
                                              tpy: Tpy, tmp_path: Path) -> None:
    found = _errors(source, tpy, tmp_path)
    assert len(found) == len(errors) and all(map(str.startswith, found, errors)), found


def test_a_type_the_library_does_not_declare_is_an_error(tpy: Tpy, tmp_path: Path) -> None:
    """Sema takes the name from its own table."""
    [found] = _errors("def f():\n    x: int16 = 3\n    print(1)\nf()\n".replace(
        "def f", "from tpy import int16\ndef f"), tpy, tmp_path)
    assert found == "3: error: internal: no declaration of tpy.int16 (from the library)"


@pytest.mark.parametrize("source, error", [
    ("@native\ndef g(n: int32) -> int32: ...\nprint(1)\nprint(g(1))\n",
     "5:the native function g"),
    ("@native\ndef __init__(n: int32) -> None: ...\n__init__(1)\n",
     "4:the native function __init__"),
    ("@native(cpp_template='static_cast<{cpp}>({0})')\ndef g(n: int32) -> int32: ...\n\n"
     "def f() -> None:\n    print(1)\n    g(1)\n",
     "7:the C++ text 'static_cast<{cpp}>({0})' of g"),
    ("@native(cpp_template='{0}', transient=True)\ndef same(n: int) -> int: ...\n"
     "@native(cpp_template='take({0})', transient=True, result={'x': 'adopts'})\n"
     "def show(x: readonly[Equatable]) -> str: ...\n\n"
     "def f(n: int) -> None:\n    print(show(same(n)))\nf(1)\n",
     "8:a value that is only lent to what may take it over"),
], ids=["bound", "init", "placeholder", "lent"])
def test_what_later_passes_cannot_do_is_an_error_at_its_line(source: str, error: str,
                                                             tpy: Tpy, tmp_path: Path) -> None:
    assert _errors("from tpy.extern import native\n" + source, tpy, tmp_path) == [error]


def test_everything_that_later_passes_cannot_do_is_told(tpy: Tpy, tmp_path: Path) -> None:
    assert _errors("""\
from tpy.extern import native
@native
def g(n: int32) -> int32: ...
@native(cpp_template='static_cast<{cpp}>({0})')
def h(n: int32) -> int32: ...

def k(n: int32) -> int32:
    while n < 1:
        g(1)
        n = h(2)
    return g(3)

print(k(1))
print(g(1))

def m() -> None:
    g(4)
""", tpy, tmp_path) == [
        "9:the native function g",
        "10:the C++ text 'static_cast<{cpp}>({0})' of h",
        "11:the native function g",
        "14:the native function g",
        "17:the native function g"]


def test_a_native_function_of_a_module_with_headers_is_an_error(tpy: Tpy, tmp_path: Path) -> None:
    (tmp_path / "part.py").write_text(
        '__tpy__ = {"mod": "native", "includes": ["a.h"]}\nfrom tpy import int32\n'
        "from tpy.extern import native\n\n@native(cpp_template='a({0})')\n"
        "def g(n: int32) -> int32: ...\n")
    assert _errors("from part import g\nprint(1)\ng(1)\n", tpy, tmp_path) == [
        "3:g, whose module names a C++ header,"]


@pytest.fixture
def cxx(pytestconfig: pytest.Config) -> list[str]:
    """The C++ compiler of the session, to look at a file without running it."""
    try:
        config = CppCompilerConfig.from_env(cxx=pytestconfig.getoption("--cxx"))
    except (CompilerNotFoundError, ToolchainUnsupportedError):
        pytest.skip("no C++ compiler")
    return [*config.compiler, "-std=c++23", "-I", str(_REPO / "runtime/cpp/include")]


def test_cpp_compilers_warn_of_no_missing_result(cxx: list[str], tmp_path: Path) -> None:
    (tmp_path / "prog.py").write_text(_HEAD + """\
def say(n: int32) -> int32:
    print(n)
    return n

def a(x: int32) -> int32:
    if say(x) < say(4) or True:
        return 2

def b(x: int32) -> int32:
    while x < 4 or True:
        if x > 7:
            return x
        x += 1

def c(x: int32) -> int32:
    if x < 1:
        return 1
    else:
        while True:
            x -= 1
            if x < 0:
                return 7

def d(x: int32) -> int32:
    while True:
        for i in range(x):
            if i > 3:
                break
        x += 1
        if x > 9:
            return x

print(a(1) + b(1) + c(1) + d(1))
""")
    done = _run([sys.executable, "-P", "-c", "import sys; from tpyc.cli import main_tpyc; "
                 "sys.exit(main_tpyc())", *_on("minimal", tmp_path), "prog.py", "-o", "out"],
                tmp_path)
    assert done.returncode == 0, done.stderr
    done = _run([*cxx, "-I", "out/include", "-Wall", "-Wextra", "-c", "out/src/prog.cpp",
                 "-o", "prog.o"], tmp_path)
    assert done.returncode == 0 and "-Wreturn-type" not in done.stderr, done.stderr


def test_every_macro_of_the_headers_is_known(cxx: list[str], tmp_path: Path) -> None:
    """One that is a name in Python, too, would replace it in the C++."""
    source = tmp_path / "all.cpp"
    source.write_text("#include <tpy/tpy.hpp>\n")
    done = _run([*cxx, "-E", "-dM", str(source)], tmp_path)
    assert done.returncode == 0, done.stderr
    macros = {line.split()[1].split("(")[0] for line in done.stdout.splitlines()
              if line.startswith("#define ")}
    assert {"NULL", "EOF", "errno"} <= macros
    missing = sorted(m for m in macros if escape_cpp_name(m) in macros)
    assert not missing, f"add to _MACROS in tpyc/cpp_names.py: {' '.join(missing)}"


@pytest.mark.parametrize("name", ["errno", "EOF", "std", "tpyapp", "_CACHE"])
def test_a_module_may_have_any_name(name: str, tpy: Tpy, tmp_path: Path) -> None:
    function = "def double(n: int32) -> int32:\n    print(n)\n    return n * 2\n"
    entry, prog = tmp_path / f"{name}.py", tmp_path / "prog.py"
    entry.write_text(f"{_HEAD}{function}_X = 4\nprint(double(_X))\n")
    outs = [tpy(*_on("minimal", tmp_path), entry.name)]
    entry.write_text(_HEAD + function)
    prog.write_text(f"{_HEAD}from {name} import double\nprint(double(2))\n")
    outs.append(tpy(*_on("minimal", tmp_path), prog.name))
    assert [(o.returncode, o.stdout) for o in outs] == [(0, "4\n8\n"), (0, "2\n4\n")], [
        o.stderr for o in outs]


def test_what_a_native_function_gives_is_a_new_number(tpy: Tpy, tmp_path: Path) -> None:
    """Its C++ may give the number that a variable holds, as a function in TPy never does."""
    (tmp_path / "prog.py").write_text(_HEAD + """\
from tpy.extern import native
G: int = 100000000000000000000

@native(cpp_template="{0}", transient=True)
def same(n: int) -> int: ...

@native(cpp_template="G")
def current() -> int: ...

def sets(n: int) -> int:
    global G
    G = 2
    return n

def reset() -> int:
    global G
    G = 100000000000000000000
    return 0

print(sets(same(G)) + reset())
print(sets(same(same(G))) + reset())
print(sets(same(+G)) + reset())
print(sets(current()) + reset())

def local() -> int:
    kept = same(G)
    sets(1)
    return kept

print(local() + reset())
kept = same(G)
sets(1)
print(kept)
""")
    done = tpy(*_on("minimal", tmp_path), "prog.py")
    assert (done.returncode, done.stdout) == (0, "100000000000000000000\n" * 6), done.stderr


def test_what_a_native_function_gives_stays_without_a_variable_of_the_module(
        tpy: Tpy, tmp_path: Path) -> None:
    """Two that declare nothing may share a number that only their C++ knows."""
    (tmp_path / "prog.py").write_text(_HEAD + """\
from tpy.extern import native

@native(cpp_template="[](int32_t k) -> const ::tpy::BigInt& {{ static ::tpy::BigInt x(0); "
                     "x = ::tpy::BigInt(k); return x; }}({0})")
def state(k: int32) -> int: ...

def f(n: int, k: int32) -> int:
    if k == 0:
        return n
    # Not in the call, where its check for an overflow would have the number saved, too.
    less = k - 1
    r = f(state(k), less)
    print(n)
    return r

print(f(9, 3))
""")
    done = tpy(*_on("minimal", tmp_path), "prog.py")
    assert (done.returncode, done.stdout) == (0, "2\n3\n9\n1\n"), done.stderr


@pytest.mark.parametrize("value, error", [
    ("n % (n - n)", "ZeroDivisionError: integer modulo by zero"),
    ("n / (n - n)", "ZeroDivisionError: division by zero"),
    ("int(int8(n - 71))", "OverflowError: int8 overflow"),
    ("int(uint8(-n))", "OverflowError: uint8 overflow"),
    ("int(int64(n * 100000000000000000))", "OverflowError: int64 overflow"),
    ("int(uint64(n * 100000000000000000))", "OverflowError: uint64 overflow"),
    # Converted without a word in the program.
    ("due(n * 1000000000000000000)", "OverflowError: int32 overflow"),
])
def test_an_int_that_does_not_do_fails(value: str, error: str, tpy: Tpy, tmp_path: Path) -> None:
    (tmp_path / "prog.py").write_text(
        f"{_HEAD}def due(n: int) -> int32:\n    return n\n"
        f"def f(n: int) -> None:\n    print({value})\nprint(1)\nf(200)\nprint(2)\n")
    done = tpy(*_on("minimal", tmp_path), "prog.py")
    assert done.returncode != 0 and done.stdout == "1\n", done.stderr
    assert error in done.stderr


def test_an_int_and_the_other_numbers_of_fixed_size(tpy: Tpy, tmp_path: Path) -> None:
    """Those that the minimal library does not have."""
    (tmp_path / "prog.py").write_text("""\
from tpy import *
from testlib import print

def f(a: int16, b: uint16, c: uint32) -> None:
    print(int(a))
    print(int(b))
    print(int(c))

def back(n: int, m: int, k: int) -> None:
    f(int16(n), uint16(m), uint32(k))

f(-32768, 65535, 4294967295)
back(-32768, 0, 0)
back(32767, 65535, 4294967295)
""")
    done = tpy(*_on("real", tmp_path), "prog.py")
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == [
        "-32768", "65535", "4294967295", "-32768", "0", "0", "32767", "65535", "4294967295"]


def test_builtin_functions_that_are_native(tpy: Tpy, tmp_path: Path) -> None:
    """Of the real library: the minimal one does not have them. What `hash` gives is not
    Python's number, but equal values have equal ones."""
    (tmp_path / "prog.py").write_text("""\
from tpy import *
from testlib import print
TEXT = "it's"
DATA = b"some bytes"
BIG: int = -100000000000000000000

def texts(s: str, b: bytes) -> None:
    own = s + "!"
    view = s
    print(repr(s))
    print(repr(own))
    print(repr(view))
    print(repr("a" + repr(b)))
    print(repr(TEXT))
    print(repr(DATA + b"!"))
    print(hash(own) == hash(s + "!"))
    print(hash(view) == hash(own))
    print(hash(DATA) == hash(b))

def numbers(n: int, k: int32, x: float) -> None:
    print(abs(n))
    print(abs(BIG + 1))
    print(abs(k) + abs(k - 1))
    print(abs(x))
    print(pow(n, 2))
    print(pow(k, 3))
    print(pow(x, 2.0))
    print(repr(n))
    print(repr(k))
    print(repr(x))
    print(repr(k < 1))
    print(hash(n) == hash(BIG))
    print(hash(k) == hash(k + 1))
    print(hash(x) == hash(x + 0.0))

def codes(c: str) -> None:
    same = c
    print(ord(c))
    print(ord(same) - ord("a"))
    print(ord(c + ""))

texts("a text", b"some bytes")
numbers(-100000000000000000000, -5, -2.5)
codes("z")
r = repr(TEXT)
r += "."
print(r)
if ord("b") > abs(-97):
    print(pow(abs(-2), 10))
""")
    done = tpy(*_on("real", tmp_path), "prog.py")
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [
        "'a text'", "'a text!'", "'a text'", "\"ab'some bytes'\"", "\"it's\"", "b'some bytes!'",
        "True", "False", "True",
        "100000000000000000000", "99999999999999999999", "11", "2.5",
        "10000000000000000000000000000000000000000", "-125", "6.25",
        "-100000000000000000000", "-5", "-2.5", "True", "True", "False", "True",
        "122", "25", "122", "\"it's\".", "1024"]


# The whole numbers that a type has without a gap, and values to compare, as a program writes them.
# Two neighbours at the limit, which are equal in a type that is too small. Each value is exactly
# one of its type: the test itself has no float32.
_NOT_A_NUMBER = "1e308 * 10.0 - 1e308 * 10.0"
_ALL = float("inf")
_NUMBERS: dict[str, tuple[float, float, list[str]]] = {
    "bool": (0, 1, ["False", "True"]),
    **{f"int{n}": (-2 ** (n - 1), 2 ** (n - 1) - 1,
                   [str(-2 ** (n - 1)), "-1", "1", str(2 ** (n - 1) - 2),
                    str(2 ** (n - 1) - 1)]) for n in (8, 16, 32, 64)},
    **{f"uint{n}": (0, 2 ** n - 1, ["0", "1", str(2 ** n - 2), str(2 ** n - 1)]) for n in (8, 16, 32, 64)},
    "int": (-_ALL, _ALL, [str(-2 ** 70), "-1", "1", str(2 ** 63), str(2 ** 70), str(2 ** 70 + 1)]),
    "float32": (-2 ** 24, 2 ** 24, ["-0.5", "1.0", "16777216.0", f"float32({_NOT_A_NUMBER})"]),
    "float": (-2 ** 53, 2 ** 53, ["-0.5", "1.0", "16777216.0", "16777217.0", "2147483647.5",
                                    _NOT_A_NUMBER]),
}
_COMPARISONS = ["a < b", "a <= b", "a == b", "a != b", "a >= b", "a > b"]


def _has_every_value_of(one: str, other: str) -> bool:
    (low, high, _), (other_low, other_high, _) = _NUMBERS[one], _NUMBERS[other]
    return (low <= other_low and other_high <= high
            and (one.startswith("float") or not other.startswith("float")))


def _comparing(pairs: list[tuple[str, str]]) -> list[str]:
    return ["from tpy import *\nfrom testlib import print\n", *(
        f"def f{i}(a: {a}, b: {b}) -> None:\n" + "".join(f"    print({c})\n" for c in _COMPARISONS)
        for i, (a, b) in enumerate(pairs))]


def test_two_numbers_compare_as_in_python_or_not_at_all(tpy: Tpy, tmp_path: Path) -> None:
    """Every type beside every other: where one of the two has all values of the other."""
    right, refused, not_yet = [], [], []
    for a, b in itertools.product(_NUMBERS, repeat=2):
        if not _has_every_value_of(a, b) and not _has_every_value_of(b, a):
            refused.append((a, b))
        elif a != b and "bool" in (a, b):
            not_yet.append((a, b))
        else:
            right.append((a, b))
    options = _on("real", tmp_path)

    def is_error(pairs: list[tuple[str, str]], message: str) -> None:
        source = "".join(_comparing(pairs))
        (tmp_path / "prog.py").write_text(source)
        done = tpy(*options, "prog.py")
        assert done.returncode == 1 and done.stdout == "", done.stderr
        found = [e.split(":")[1:4] for e in done.stderr.splitlines() if ": error: " in e]
        lines = [n for n, line in enumerate(source.splitlines(), 1) if "print(" in line]
        each = [pair for pair in pairs for _ in _COMPARISONS]
        assert sorted((int(line), text.strip()) for line, _error, text in found) == [
            (line, message.format(a, b)) for line, (a, b) in zip(lines, each, strict=True)]

    is_error(refused, "Cannot compare {} with {}")
    is_error(not_yet, "compiling a conversion from one type to another is not supported yet")

    program = _comparing(right)
    expected: list[tuple[str, str]] = []
    for i, (a, b) in enumerate(right):
        for x, y in itertools.product(_NUMBERS[a][2], _NUMBERS[b][2]):
            program.append(f"f{i}({x}, {y})\n")
            values = {"a": eval(x, {"float32": float}), "b": eval(y, {"float32": float})}
            expected += [(f"{a} {x}, {b} {y}: {c}", str(eval(c, values))) for c in _COMPARISONS]
    (tmp_path / "prog.py").write_text("".join(program))
    done = tpy(*options, "prog.py")
    assert done.returncode == 0, done.stderr
    found = done.stdout.split()
    wrong = [f"{what} is {answer}, not {f}"
             for (what, answer), f in zip(expected, found, strict=True) if f != answer]
    assert not wrong, "\n".join(wrong)


def test_a_function_that_allocates_nothing_may_use_an_int(tpy: Tpy, tmp_path: Path) -> None:
    """Nothing checks yet what it does."""
    (tmp_path / "prog.py").write_text("""\
from tpy import *
from tpy import noalloc
from testlib import print

@noalloc
def next_one(n: int) -> int:
    n = n + 1
    return n

@noalloc
def square(n: int) -> int:
    return n * n

@noalloc
def total(n: int) -> int:
    all: int = 0
    for i in range(n):
        all += i
    return all

print(next_one(100000000000000000000))
print(square(100000000000000000000))
print(total(5))
""")
    done = tpy(*_on("real", tmp_path), "prog.py")
    assert done.returncode == 0, done.stderr
    assert done.stdout == (
        "100000000000000000001\n10000000000000000000000000000000000000000\n10\n")
