"""The emission's phase order: every module of a program is lowered, MIR
analyzes it, and only then is any C++ printed -- and printing reads only
what lowering stored (`Compiler.emit_program`, `LoweredModule`)."""

from __future__ import annotations

import ast
import dataclasses
import sys
from pathlib import Path

import pytest

from .cli import main_tpyc
from .codegen_cpp import gen_async
from .codegen_cpp.analyzed import AnalyzedModule
from .codegen_cpp.context import CodeGenError
from .codegen_cpp.generator import CodeGenerator
from . import compiler as compiler_module
from .compilation_context import activate_compiler
from .codegen_cpp.functions import DefaultSite
from .compiler import Compiler
from .thir.constants import emit_constant
from .thir.nodes import THIRDefaultConstruct
from .typesys import SlotKind
from .mir import collect as mir_collect
from .mir.collect import MIRVerdictStatus
from .thir import constants, lower
from .thir.lower import convert, resumable
from .thir.module import LoweredModuleSealed
from .thir.testutil import _STDLIB_DIRS

# Every body kind the scope matrix lists, across modules: plain functions
# and methods, an @auto_readonly clone pair, a property, constructors with a
# default and an inherited one, a field default, a Final global and a class
# constant read by a default, open generic `None` defaults (on a free
# function and on generator / async methods of a record whose member shadows
# a local type), generator and async frames (free and method, a frame
# factory default), header and .cpp-resident genexprs, a nested def, a
# lambda, an overload set, module-level code, and an import cycle (a
# `_fwd.hpp`).
_MAIN = """\
from typing import Callable, Final, Iterator, overload
from tpy import auto_readonly, int32
import cyc_a
import helper

LIMIT: Final = 3


class Box[T]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value


class Tag:
    n: int32

    def __init__(self) -> None:
        self.n = 0


class S:
    Tag: int32

    def __init__(self) -> None:
        self.Tag = 1

    def items[T](self, x: Box[T] | None = None) -> Iterator[int32]:
        yield self.Tag

    def plain[T](self, x: Box[T] | None = None) -> int32:
        return self.Tag

    async def aitems[T](self, x: Box[T] | None = None) -> int32:
        return self.Tag


class C:
    K: Final = 2
    x: int32
    w: int32 = 5

    def __init__(self, x: int32 = 1) -> None:
        self.x = x

    def m(self, n: int = LIMIT) -> int:
        return n * C.K

    @auto_readonly
    def get(self) -> int32:
        return self.x

    @property
    def twice(self) -> int32:
        return self.x * 2

    def items(self) -> Iterator[int32]:
        yield self.x

    async def am(self) -> int32:
        return self.x


class D(C):
    pass


def pick[T](a: T, b: T | None = None) -> T:
    if b is None:
        return a
    return b


def total[T](xs: list[T]) -> int:
    return sum(1 for _ in xs)


def gen(xs: list[int32], k: int32 = 2) -> Iterator[int32]:
    for x in xs:
        yield x * k


async def a() -> int:
    return 1


def apply(f: Callable[[int32], int32], v: int32) -> int32:
    return f(v)


def nested(n: int32) -> int32:
    def inner(m: int32) -> int32:
        return m + n
    return apply(lambda v: v + 1, inner(n))


@overload
def ov(x: int32) -> int32: ...
@overload
def ov(x: str) -> str: ...
def ov(x: int32 | str) -> int32 | str:
    return x


def main() -> None:
    xs = [1, 2]
    c = C()
    d = D(4)
    print(sum(x for x in gen(xs)), c.m(), c.get(), pick(4), c.twice, d.x, c.w)
    print(sum(helper.count(3)), helper.scaled(5), sum(c.items()), total(xs), nested(2))
    print(sum(S().items[int32]()), ov(1), cyc_a.fa())


total_v = sum(v for v in [1, 2, 3])
main()
"""

_HELPER = """\
from typing import Final, Iterator
from tpy import int32

STEP: Final = 2


def scaled(n: int32, k: int32 = STEP) -> int32:
    return n * k


def count(n: int32) -> Iterator[int32]:
    i = 0
    while i < n:
        yield i
        i += 1
"""

_CYC_A = """\
from tpy import int32
import cyc_b


def fa(n: int32 = 1) -> int32:
    return cyc_b.fb(n)
"""

_CYC_B = """\
from tpy import int32
import cyc_a


def fb(n: int32) -> int32:
    return n + 1


def call() -> int32:
    return cyc_a.fa()
"""

# An extension module: glue defaults on a function, a constructor and a
# method.
_EXT = """\
__tpy__ = {"mod": "ext"}
from tpy.extern import export
from tpy import int32


@export
def f(x: int32 | None = 1, s: str = "a") -> int32:
    return 0 if x is None else x


@export
class K:
    n: int32

    def __init__(self, n: int32 = 3) -> None:
        self.n = n

    def add(self, k: int32 = 2) -> int32:
        return self.n + k
"""


def _write(tmp_path: Path) -> Path:
    for name, text in (("helper", _HELPER), ("cyc_a", _CYC_A),
                       ("cyc_b", _CYC_B), ("main", _MAIN)):
        (tmp_path / f"{name}.py").write_text(text)
    return tmp_path / "main.py"


def _program(tmp_path: Path, entry: 'Path | None' = None) -> tuple[Compiler, list]:
    compiler = Compiler(entry or _write(tmp_path), lib_dirs=_STDLIB_DIRS)
    modules = compiler.compile()
    return compiler, modules


def _user(compiler: Compiler, modules: list) -> list:
    return [m for m in modules if compiler.is_user_module(m)]


def _mir(seen: list):
    """The build's MIR phase over the user modules, recorded."""
    def run(compiler: Compiler, lowered: list):
        seen.append(("mir", [m.name for m, _ in lowered]))
        return compiler.mir_verdicts(
            [(m, low) for m, low in lowered if compiler.is_user_module(m)],
            certify_storage=True, strict=True)
    return run


def test_every_module_lowers_before_mir_and_mir_before_any_print(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    compiler, modules = _program(tmp_path)
    user = _user(compiler, modules)
    seen: list = []
    lower_, print_ = CodeGenerator.lower_module, CodeGenerator.print_module

    def lowering(self, module, name, *args, **kwargs):
        seen.append(("lower", name))
        return lower_(self, module, name, *args, **kwargs)

    def printing(self, analyzed):
        seen.append(("print", analyzed.lowered.module_name))
        return print_(self, analyzed)

    monkeypatch.setattr(CodeGenerator, "lower_module", lowering)
    monkeypatch.setattr(CodeGenerator, "print_module", printing)
    compiler.emit_program(user, mir=_mir(seen))
    names = [m.name for m in user]
    assert seen == ([("lower", n) for n in names]
                    + [("mir", names)]
                    + [("print", n) for n in names])


def _forbid_lowering(monkeypatch: pytest.MonkeyPatch):
    """A MIR phase that seals the door: once it runs, every lowering entry
    point raises."""
    def forbidden(*_args, **_kwargs):
        raise AssertionError("lowered while printing")

    def seal(compiler: Compiler, lowered: list):
        assert all(low.sealed for _m, low in lowered)
        for owner, name in ((lower, "lower_function"),
                            (lower, "lower_constructor"),
                            (lower, "lower_top_level"),
                            (gen_async, "build_resumable_frame"),
                            (resumable, "lower_resumable"),
                            (constants, "lower_constant_node"),
                            (constants, "lower_default_node"),
                            (constants, "open_none_node"),
                            (constants, "trait_none"),
                            (convert, "trait_none")):
            monkeypatch.setattr(owner, name, forbidden)
        return {}, []
    return seal


def test_printing_never_lowers(tmp_path: Path,
                               monkeypatch: pytest.MonkeyPatch) -> None:
    compiler, modules = _program(tmp_path)
    emission = compiler.emit_program(modules, mir=_forbid_lowering(monkeypatch))
    by_name = {m.compiled.name: m.sources for m in emission.modules}
    assert "__gen_gen" in by_name["main"].hpp
    assert by_name["cyc_a"].fwd is not None


# Defaults whose frames lower first: a generator or async method's default
# in a record a protocol needs defined early, and an `Fn` parameter's.
_EARLY = """\
from typing import Protocol, Iterator
from tpy import int32

class P(Protocol):
    def size(self) -> int32: ...

class A:
    def size(self) -> int32:
        return 2
    def values(self, n: int32 = 1) -> Iterator[int32]:
        yield n
    async def avalues(self, n: int32 = 1) -> int32:
        return n

class Box[T: P]:
    value: T

class Reader(Protocol):
    def get(self) -> Box[A]: ...

print(2)
"""

_FN_DEFAULT = """\
from tpy import Fn
from tpy import int32
def run[T](val: T, f: Fn[[T], T] = None) -> T:
    return val
print(1)
"""


@pytest.mark.parametrize("source", [_EARLY, _FN_DEFAULT], ids=["early_frames", "fn_default"])
def test_printing_these_never_lowers(source: str, tmp_path: Path,
                                     monkeypatch: pytest.MonkeyPatch) -> None:
    entry = tmp_path / "main.py"
    entry.write_text(source)
    compiler, modules = _program(tmp_path, entry)
    emission = compiler.emit_program(modules, mir=_forbid_lowering(monkeypatch))
    assert all(m.sources is not None for m in emission.modules)


def test_printing_the_extension_glue_never_lowers(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    entry = tmp_path / "ext.py"
    entry.write_text(_EXT)
    compiler, modules = _program(tmp_path, entry)
    emission = compiler.emit_program(modules, mir=_forbid_lowering(monkeypatch))
    glue = next(m for m in emission.modules if m.compiled.is_entry_point).sources.ext_glue
    assert glue is not None and "PyInit_ext" in glue


def test_module_order_does_not_change_the_cpp(tmp_path: Path) -> None:
    # Each module lowers and prints under its own render env, so lowering
    # the modules in the reverse order prints the same C++.
    compiler, modules = _program(tmp_path)
    forward = {m.compiled.name: m.sources
               for m in compiler.emit_program(modules).modules}
    backward = {m.compiled.name: m.sources
                for m in compiler.emit_program(list(reversed(modules))).modules}
    assert forward == backward


def _cli(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture,
         *argv: str) -> tuple[int, str, str]:
    monkeypatch.setattr(sys, "argv", ["tpyc", *argv])
    rc = main_tpyc()
    out = capsys.readouterr()
    return rc, out.out, out.err


def test_a_build_prints_with_the_verdicts_its_warnings_read(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture) -> None:
    # The printer gets the very verdicts MIR produced -- an @auto_readonly
    # pair each its own, an overload stub's row (no body) kept -- and the
    # warning report reads their analyses.
    _write(tmp_path)
    monkeypatch.chdir(tmp_path)
    printed: dict[str, AnalyzedModule] = {}
    reported: list = []
    print_, report = CodeGenerator.print_module, Compiler.report_mir_warnings

    def printing(self, analyzed):
        printed[analyzed.lowered.module_name] = analyzed
        return print_(self, analyzed)

    def reporting(self, collected, *args, **kwargs):
        reported.append(kwargs.get("analyzed"))
        return report(self, collected, *args, **kwargs)

    monkeypatch.setattr(CodeGenerator, "print_module", printing)
    monkeypatch.setattr(Compiler, "report_mir_warnings", reporting)
    rc, _out, err = _cli(monkeypatch, capsys, "main.py", "-o", "out")
    assert rc == 0, err
    main = printed["main"]
    assert main.verdicts
    # A build asks for no storage certificate: its verdicts say so.
    assert all(v.storage is None for v in main.verdicts)
    assert not any(v.status is MIRVerdictStatus.CERTIFIED for v in main.verdicts)
    assert any(v.describe().startswith("covered (storage: not checked)")
               for v in main.verdicts)
    clones = [tf for f, tf in main.lowered.thir_functions.items() if f.name == "get"]
    assert len(clones) == 2
    pair = [main.verdict_of(tf) for tf in clones]
    assert all(v is not None for v in pair) and pair[0] is not pair[1]
    assert all(any(v is row for row in main.verdicts) for v in pair)
    assert any(v.name == "ov" and v.function is None for v in main.verdicts)
    [analyzed] = reported
    ast_main = next(tree for tree in analyzed if tree is main.lowered.inputs.module)
    pairs = analyzed[ast_main]
    assert pairs == [(v.function, v.analyses) for v in main.verdicts
                     if v.analyses is not None]
    assert all(f is v.function for (f, _a), v in zip(
        pairs, [v for v in main.verdicts if v.analyses is not None]))


def test_dump_thir_names_a_generator_frame_a_generator(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture) -> None:
    _write(tmp_path)
    monkeypatch.chdir(tmp_path)
    rc, out, err = _cli(monkeypatch, capsys, "main.py", "--dump-thir")
    assert rc == 0, err
    assert "frame gen [generator]:" in out, out
    assert "frame a [async]:" in out, out


def test_dump_code_prints_the_builds_cpp(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture) -> None:
    _write(tmp_path)
    monkeypatch.chdir(tmp_path)
    rc, dumped, err = _cli(monkeypatch, capsys, "main.py", "--dump-code")
    assert rc == 0, err
    rc, _out, err = _cli(monkeypatch, capsys, "main.py", "-o", "out")
    assert rc == 0, err
    for name in ("main", "helper", "cyc_a", "cyc_b"):
        for header, path in ((f"include/{name}.hpp", f"out/include/{name}.hpp"),
                             (f"src/{name}.cpp", f"out/src/{name}.cpp")):
            text = (tmp_path / path).read_text()
            assert f"// === {header} ===\n{text}\n" in dumped, header


# Within a module, lowering runs in one fixed order -- plain bodies, frames
# and their leaves, constant initializers, defaults, the module init -- so
# a frame's refusal is reported ahead of a default's, wherever they sit.
_FIXED_ORDER = """\
from typing import Final, Self
from tpy import int32

NAMES: Final[tuple[str, int32]] = ("n", 1)

def first(x: tuple[str, int32] = NAMES) -> int32:
    return x[1]

class CM:
    def __init__(self, x: int32) -> None:
        pass
    def __enter__(self) -> Self:
        return self
    def __exit__(self, a, b, c) -> None:
        pass

async def value() -> int32:
    return 1

async def later() -> None:
    with CM(await value()) as a, CM(await value()) as b:
        print(1)
"""


def test_a_module_lowers_in_one_fixed_order(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture) -> None:
    (tmp_path / "main.py").write_text(_FIXED_ORDER)
    monkeypatch.chdir(tmp_path)
    rc, _out, err = _cli(monkeypatch, capsys, "main.py", "-o", "out")
    assert rc == 1
    errors = [line for line in err.splitlines() if ": error:" in line]
    assert errors and errors[0].startswith("main.py:21: error:"), err



_DEFAULT_ONLY = _FIXED_ORDER.split("class CM:")[0]

_PAIR_FINAL = """\
from typing import Final
from tpy import char, int32

NAMES: Final[tuple[str, int32]] = ("n", 1)

def first(x: tuple[str, int32] = NAMES) -> int32:
    return x[1]

PAIR: Final[tuple[char, int32]] = (char(65), 1)
"""

_INIT_AFTER_DEFAULT = """\
from typing import Final
from tpy import int32

NAMES: Final[tuple[str, int32]] = ("n", 1)

def first(x: tuple[str, int32] = NAMES) -> int32:
    return x[1]

class Node:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x


g: Node | None = None
i = 0
while i < 3:
    g = Node(i)
    i += 1
"""


@pytest.mark.parametrize("source,first", [
    pytest.param(_DEFAULT_ONLY, "main.py:6: error: default value", id="default_alone"),
    # Constant initializers lower before defaults.
    pytest.param(_PAIR_FINAL, "main.py:9: error: in the initializer of 'PAIR'",
                 id="constant_before_default"),
    # The module init lowers after them.
    pytest.param(_INIT_AFTER_DEFAULT, "main.py:6: error: default value",
                 id="default_before_module_init"),
])
def test_the_fixed_order_names_the_first_error(
        source: str, first: str, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    (tmp_path / "main.py").write_text(source)
    monkeypatch.chdir(tmp_path)
    rc, _out, err = _cli(monkeypatch, capsys, "main.py", "-o", "out")
    assert rc == 1
    errors = [line for line in err.splitlines() if ": error:" in line]
    assert errors and errors[0].startswith(first), err


_EMBEDDING_CYCLE = """\
import asyncio
from tpy import int32


async def ping(n: int32) -> int32:
    if n <= 0:
        return 0
    return await pong(n - 1)


async def pong(n: int32) -> int32:
    await asyncio.sleep(0)
    return await ping(n - 1)


def main() -> None:
    print(1)


main()
"""


@pytest.mark.parametrize("source,refused,later", [
    pytest.param(_FIXED_ORDER, "later", "first", id="frame_leaves"),
    pytest.param(_EMBEDDING_CYCLE, "ping", "main", id="embedding_sort"),
])
@pytest.mark.parametrize("dump", ["--dump-thir", "--dump-mir"])
def test_a_frame_refusal_does_not_end_a_dump(
        source: str, refused: str, later: str, dump: str, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    # A frame's leaves refused, or the struct order refusing a frame, is
    # kept like any refusal: the dump goes on to every other unit.
    (tmp_path / "main.py").write_text(source)
    monkeypatch.chdir(tmp_path)
    rc, out, err = _cli(monkeypatch, capsys, "main.py", dump)
    assert rc == 0, err
    if dump == "--dump-thir":
        assert f"{refused}: <rejected:" in out, out
        assert "fn __tpy_init() -> None:" in out, out
    assert f"{later}@" in out or f"fn {later}" in out, out


def test_a_single_module_entry_point_lowers_no_glue_default(
        tmp_path: Path) -> None:
    # Strings are a module's own C++: no glue is printed, so none of its
    # defaults lower.
    entry = tmp_path / "ext.py"
    entry.write_text(_EXT)
    compiler, modules = _program(tmp_path, entry)
    ext = next(m for m in modules if m.is_entry_point)
    _sources, codegen = compiler._generate_to_strings(ext, None)
    sites = {site for uses in codegen.ctx.lowered.defaults.values() for site in uses}
    assert DefaultSite.GLUE not in sites and DefaultSite.DECL in sites
    emission = compiler.emit_program(modules)
    lowered = emission.modules[-1].lowered
    assert any(DefaultSite.GLUE in uses for uses in lowered.defaults.values())


def test_glue_defaults_lower_before_the_module_init(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The glue's defaults are defaults: they lower with the others, before
    # the module init.
    entry = tmp_path / "ext.py"
    entry.write_text(_EXT + "\nprint(f())\n")
    compiler, modules = _program(tmp_path, entry)
    seen: list[str] = []
    init, default = CodeGenerator._lower_module_init, CodeGenerator._lower_default_use

    def lowering_init(self, module, lowered):
        seen.append("init")
        return init(self, module, lowered)

    def lowering_default(self, use, lowered):
        seen.append(use.site.name)
        return default(self, use, lowered)

    monkeypatch.setattr(CodeGenerator, "_lower_module_init", lowering_init)
    monkeypatch.setattr(CodeGenerator, "_lower_default_use", lowering_default)
    compiler.emit_program([m for m in modules if m.is_entry_point])
    assert "GLUE" in seen and seen[-1] == "init", seen


def test_a_native_modules_union_field_default_needs_no_initializer(
        tmp_path: Path) -> None:
    # A native module prints declarations only: the union member sema landed
    # for its field's default has no initializer to be applied in.
    (tmp_path / "nativebits.py").write_text(
        '__tpy__ = {"mod": "native"}\n'
        "from tpy.extern import native\n"
        "from tpy import int32\n"
        "@native\n"
        "class Bits:\n"
        "    val: int32 | str = 1\n")
    entry = tmp_path / "main.py"
    entry.write_text("import nativebits\nprint(1)\n")
    compiler, modules = _program(tmp_path, entry)
    emission = compiler.emit_program(modules)
    assert all(m.sources is not None for m in emission.modules)


def _macro_static_calc(tmp_path: Path, first: str, call: str) -> Path:
    """A program whose class macro builds a static method `calc` with
    `ast.function` (`is_method` left False), its first default `first`;
    the program calls `call`."""
    (tmp_path / "builder.py").write_text(
        '__tpy__ = {"mod": "macro"}\n'
        "from tpyc.macro_api import ClassInfo, class_macro, ast, types\n"
        "@class_macro\n"
        "def builder(cls: ClassInfo) -> None:\n"
        "    cls.add_method(ast.function(\n"
        '        "calc",\n'
        '        [("names", types.tuple([types.str, types.int32])\n'
        f'          if {first!r} == "NAMES" else types.int32),\n'
        '         ("item", types.own(types.optional(types.named("Item"))))],\n'
        '        types.int32, [ast.return_(ast.quote_expr("1"))],\n'
        "        is_staticmethod=True,\n"
        f'        defaults=[ast.quote_expr({first!r}), ast.quote_expr("None")]))\n')
    entry = tmp_path / "main.py"
    entry.write_text(
        "from typing import Final\n"
        "from tpy import int32\n"
        "from builder import builder\n"
        'NAMES: Final[tuple[str, int32]] = ("n", 1)\n'
        "class Item:\n"
        "    v: int32\n"
        "@builder\n"
        "class Box:\n"
        "    v: int32\n"
        f"print({call})\n")
    return entry


def test_a_macro_static_methods_defaults_follow_its_declaration(
        tmp_path: Path) -> None:
    # A static method a class macro builds is a method whatever `is_method`
    # the macro left (`admit_macro_methods`): its declaration prints its C++
    # defaults as a written static method's does. A tuple default refuses
    # there, as the written twin's does
    # (BUGS.md#str-tuple-final-param-default-rejects); an int32 default is
    # printed and the call with no argument compiles.
    tuple_dir = tmp_path / "tuple"
    tuple_dir.mkdir()
    compiler, modules = _program(
        tuple_dir, _macro_static_calc(tuple_dir, "NAMES", "1"))
    with pytest.raises(CodeGenError, match=r"default:call\.arg_shape\.tuple"):
        compiler.emit_program(modules)
    int_dir = tmp_path / "int"
    int_dir.mkdir()
    compiler, modules = _program(
        int_dir, _macro_static_calc(int_dir, "7", "Box.calc()"))
    emission = compiler.emit_program(modules)
    main = next(m for m in emission.modules if m.compiled.is_entry_point)
    calc = next(line for line in main.sources.hpp.splitlines() if " calc(" in line)
    assert "= 7" in calc, calc


def test_a_macro_constructors_defaults_follow_a_members(
        tmp_path: Path) -> None:
    # A constructor declares its defaults as a record member does, though
    # the class macro built it with no `is_method`: a default over a user
    # record, which a free function's declaration cannot spell, lowers and
    # prints on the constructor's.
    (tmp_path / "builder.py").write_text(
        '__tpy__ = {"mod": "macro"}\n'
        "from tpyc.macro_api import ClassInfo, class_macro, ast, types\n"
        "@class_macro\n"
        "def builder(cls: ClassInfo) -> None:\n"
        "    cls.add_method(ast.function(\n"
        '        "__init__",\n'
        '        [("item", types.own(types.optional(types.named("Item"))))],\n'
        "        types.void, [],\n"
        '        defaults=[ast.quote_expr("None")]))\n')
    entry = tmp_path / "main.py"
    entry.write_text(
        "from tpy import int32\n"
        "from builder import builder\n"
        "class Item:\n"
        "    v: int32\n"
        "@builder\n"
        "class Box:\n"
        "    v: int32 = 2\n"
        "print(Box().v)\n")
    compiler, modules = _program(tmp_path, entry)
    emission = compiler.emit_program(modules)
    main = next(m for m in emission.modules if m.compiled.is_entry_point)
    ctor = next(line for line in main.sources.hpp.splitlines()
                if " Box(" in line and "item" in line and ";" in line)
    assert "item = " in ctor, ctor


def test_an_open_none_default_lowers_without_a_cpp_type(tmp_path: Path) -> None:
    # `b: T | None = None` lowers to the None of the slot it lands in; the
    # printer supplies the slot's type.
    compiler, modules = _program(tmp_path)
    emission = compiler.emit_program(modules)
    main = next(m for m in emission.modules if m.compiled.is_entry_point)
    pick = next(f for f in main.compiled.ast.functions if f.name == "pick")
    landing = main.compiled.analyzer.ctx.default_landings.get(SlotKind.PARAM, pick, 1)
    value = main.lowered.default(landing, DefaultSite.DECL).value
    assert isinstance(value.expr, THIRDefaultConstruct)
    assert value.expr.none and value.expr.cpp_type is None
    assert "none_of<A>" in emit_constant(value, "A")
    assert "none_of<const B*>" in emit_constant(value, "const B*")


_WARNED = """\
def bound(events: list[int], tag: int, value: int) -> int:
    events.append(tag)
    return value


def alias(xs: list[int]) -> int:
    return bound(xs, 1, xs[0])


print(bound([1], 2, 3))
"""


def test_a_failed_print_reports_no_mir_warning(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture) -> None:
    # MIR's warnings join the diagnostics only once every module printed:
    # a refusal while printing reports no MIR warning.
    (tmp_path / "main.py").write_text(_WARNED)
    monkeypatch.chdir(tmp_path)
    rc, _out, err = _cli(monkeypatch, capsys, "main.py", "-o", "out")
    assert rc == 0 and "points into 'xs'" in err, err

    def refusing(self, analyzed):
        raise CodeGenError("refused while printing")

    monkeypatch.setattr(CodeGenerator, "print_module", refusing)
    rc, _out, err = _cli(monkeypatch, capsys, "main.py", "-o", "out2")
    assert rc == 1 and "refused while printing" in err, err
    assert "points into 'xs'" not in err, err


_RENDER_TABLES = frozenset({"native_cpp_names", "union_alias_names",
                            "wrapper_cpp_by_key", "local_qualified_cpp_names",
                            "local_qualified", "recursive_alias_render_scope"})
_MUTATORS = frozenset({"update", "clear", "pop", "popitem", "setdefault",
                       "__setitem__", "__delitem__"})


def _table_of(node) -> 'str | None':
    name = getattr(node, "id", getattr(node, "attr", None))
    return name if name in _RENDER_TABLES else None


def _store_sites(tree, path: str):
    """(path, enclosing function, what) for every store into a render table
    -- an item assignment or a mutating call -- or into the active render
    env."""
    def visit(node, func: str):
        for child in ast.iter_child_nodes(node):
            name = (child.name if isinstance(child, (ast.FunctionDef,
                                                     ast.AsyncFunctionDef))
                    else func)
            if isinstance(child, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
                targets = (child.targets if isinstance(child, ast.Assign)
                           else [child.target])
                for t in targets:
                    if isinstance(t, ast.Attribute) and t.attr == "render_env":
                        yield path, func, "render_env"
                    if isinstance(t, ast.Subscript) and _table_of(t.value):
                        yield path, func, "table"
            if (isinstance(child, ast.Call)
                    and isinstance(child.func, ast.Attribute)
                    and child.func.attr in _MUTATORS
                    and _table_of(child.func.value)):
                yield path, func, "table"
            yield from visit(child, name)

    yield from visit(tree, "<module>")


def test_render_tables_are_written_only_where_they_are_built() -> None:
    # A module's render env is built once (`build_render_env`) and installed
    # only by `compilation_context.rendering`; the compiler's own slot is
    # reset with a fresh compilation.
    root = Path(__file__).parent
    allowed = {("codegen_cpp/generator.py", "build_render_env", "table"),
               # build_render_env's own helper.
               ("codegen_cpp/generator.py", "register_native", "table"),
               ("compilation_context.py", "rendering", "render_env"),
               ("compiler.py", "_init_shared", "render_env"),
               ("compiler.py", "prepare", "render_env")}
    found = set()
    for path in root.rglob("*.py"):
        rel = path.relative_to(root).as_posix()
        if path.name.startswith("test_") or "/test_" in rel:
            continue
        found |= set(_store_sites(ast.parse(path.read_text()), rel))
    assert found <= allowed, sorted(found - allowed)


def test_a_store_after_the_seal_is_refused(tmp_path: Path) -> None:
    compiler, modules = _program(tmp_path)
    emission = compiler.emit_program(modules)
    lowered = next(m.lowered for m in emission.modules if m.compiled.is_entry_point)
    with pytest.raises(LoweredModuleSealed):
        lowered.thir_functions[object()] = None
    with pytest.raises(LoweredModuleSealed):
        lowered.thir_top_level = None
    landing = next(iter(lowered.defaults))
    with pytest.raises(TypeError):
        lowered.defaults[landing][object()] = None
    assert isinstance(lowered.resumable_order, tuple)
    with pytest.raises(TypeError):
        lowered.globals_plan.seen_globals["x"] = None
    with pytest.raises(dataclasses.FrozenInstanceError):
        lowered.globals_plan.final_decls = ()  # type: ignore[misc]
    with pytest.raises(LoweredModuleSealed):
        lowered.resumable_order = ()
    # The printer picks the module's headers off the import cycles.
    assert "main" not in lowered.inputs.module_cycles
    with pytest.raises(TypeError):
        lowered.inputs.module_cycles["main"] = frozenset({"main", "helper"})  # type: ignore[index]
    # So are the modules it includes and consults, apart from the lowering's.
    inputs = lowered.inputs
    for kept in (inputs.user_module_imports, inputs.all_user_modules,
                 inputs.implicit_stdlib_modules):
        assert isinstance(kept, frozenset)
    # `C.m`'s default reads the `Final` LIMIT by name.
    named = [use.value for uses in lowered.defaults.values() for use in uses.values()
             if use.value is not None and use.value.name_cpp]
    assert named
    with pytest.raises(TypeError):
        named[0].name_cpp["LIMIT"] = "0"  # type: ignore[index]


def test_the_printer_reads_the_cycles_lowering_saw(tmp_path: Path) -> None:
    # A cycle member's forward header follows the sealed cycle map, not the
    # compiler's live one.
    compiler, modules = _program(tmp_path)

    def forget_cycles(compiler: Compiler, lowered: list):
        compiler._cycle_peers.clear()
        return {}, []

    emission = compiler.emit_program(modules, mir=forget_cycles)
    printed = {m.compiled.name: m.sources for m in emission.modules}
    assert printed["cyc_a"].fwd and printed["cyc_b"].fwd


def test_the_printer_reads_the_tree_lowering_saw(tmp_path: Path) -> None:
    # A cycle member's forward header is printed off the module tree its
    # lowering kept, not the compiled module's live one.
    (tmp_path / "a.py").write_text(
        "from tpy import int32\nimport b\n"
        "class A:\n    n: int32\n    def __init__(self) -> None:\n        self.n = 1\n"
        "def fa() -> int32:\n    return b.fb()\n")
    (tmp_path / "b.py").write_text(
        "from tpy import int32\nimport a\n"
        "class B:\n    n: int32\n    def __init__(self) -> None:\n        self.n = 2\n"
        "def fb() -> int32:\n    return 2\n")
    entry = tmp_path / "main.py"
    entry.write_text("import a\nprint(a.fa())\n")

    def swap_tree(compiler: Compiler, lowered: list):
        by_name = {m.name: m for m, _low in lowered}
        by_name["a"].ast = by_name["b"].ast
        return {}, []

    compiler, modules = _program(tmp_path, entry)
    emission = compiler.emit_program(modules, mir=swap_tree)
    fwd = {m.compiled.name: m.sources.fwd for m in emission.modules}["a"]
    assert fwd is not None and "struct A;" in fwd and "struct B;" not in fwd, fwd


def test_a_mir_enumeration_failure_never_fails_the_build(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # MIR is advisory: an exception while listing a module's bodies costs
    # that module its rows, the other modules keep theirs (uncovered, for
    # the workspace's failure), and every module still prints.
    compiler, modules = _program(tmp_path)
    original = mir_collect.body_declaration

    def body_declaration(func, owner):
        if func.name == "m":
            raise RuntimeError("enumeration probe")
        return original(func, owner)

    monkeypatch.setattr(mir_collect, "body_declaration", body_declaration)
    heard: list[str] = []
    verdicts: dict[str, AnalyzedModule] = {}

    def run(compiler: Compiler, lowered: list):
        analyzed, held = compiler.mir_verdicts(
            [(m, low) for m, low in lowered if compiler.is_user_module(m)],
            certify_storage=False, on_failure=heard.append)
        verdicts.update(analyzed)
        return analyzed, held

    emission = compiler.emit_program(modules, mir=run)
    assert all(m.sources is not None for m in emission.modules
               if compiler.is_user_module(m.compiled))
    assert any(h.startswith("MIR workspace skipped") for h in heard), heard
    assert any(h.startswith("MIR bodies unlisted in main") for h in heard), heard
    assert verdicts["main"].verdicts == ()
    helper = verdicts["helper"].verdicts
    assert helper and all(v.status is MIRVerdictStatus.UNCOVERED for v in helper)


@pytest.mark.parametrize("table,message", [
    ("thir_resumable_frames", "no lowered resumable frame"),
    ("thir_resumables", "no lowered leaves"),
    ("final_inits", "no lowered initializer"),
    ("class_constants", "no lowered class constant"),
    ("defaults", "printed with no lowered value"),
])
def test_the_printer_never_falls_back_to_lowering(
        table: str, message: str, tmp_path: Path) -> None:
    # A unit lowering did not store is an internal error at print, never a
    # lowering: the printer has none of its own.
    compiler, modules = _program(tmp_path)

    def drop(compiler: Compiler, lowered: list):
        for module, low in lowered:
            if module.name == "main":
                object.__setattr__(low, "sealed", False)
                getattr(low, table).clear()
                low.sealed = True
        return {}, []

    with pytest.raises(CodeGenError, match=f"internal error: .*{message}"):
        compiler.emit_program(modules, mir=drop)


def test_each_module_prints_on_a_generator_that_lowered_nothing(
        tmp_path: Path) -> None:
    # What the printer needs is on the LoweredModule, not on the generator
    # that lowered it.
    compiler, modules = _program(tmp_path)
    for module in compiler.emit_program(modules, keep=lambda _m: True).modules:
        assert module.printer is not None
        assert module.printer is not module.codegen


def test_a_library_module_keeps_only_its_sources(tmp_path: Path) -> None:
    compiler, modules = _program(tmp_path)
    emission = compiler.emit_program(modules)
    for module in emission.modules:
        assert module.sources is not None
        kept = compiler.is_user_module(module.compiled)
        assert (module.lowered is not None) == kept


def test_finishing_a_program_forgets_the_last_emission(tmp_path: Path) -> None:
    entry = _write(tmp_path)
    compiler = Compiler(entry, lib_dirs=_STDLIB_DIRS)
    compiler.prepare()
    compiler.program_emission = object()  # type: ignore[assignment]
    compiler.finish(entry)
    assert compiler.program_emission is None


def test_a_frames_own_refusal_does_not_end_the_survey(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture) -> None:
    # A frame's admission refusal is kept like a reject: `--dump-thir` goes
    # on to the frames after it, and a build still reports it as is.
    (tmp_path / "main.py").write_text("""\
from typing import Iterator
from tpy import int32
from tpy.coro import Awaitable
async def refuses[T](x: Awaitable[T] | None, y: T) -> T:
    return y
def later() -> Iterator[int32]:
    yield 1
""")
    monkeypatch.chdir(tmp_path)
    rc, out, err = _cli(monkeypatch, capsys, "main.py", "--dump-thir")
    assert rc == 0, err
    assert "fn refuses: <rejected: async def param 'x'" in out, out
    assert "frame later [generator]:" in out, out
    rc, _out, err = _cli(monkeypatch, capsys, "main.py", "-o", "out")
    assert rc == 1 and "main.py:4: error: async def param 'x'" in err, err


def test_a_contained_mir_exception_keeps_the_bodys_row(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A build contains a MIR exception: the body keeps an uncovered row,
    # every other body its verdict.
    compiler, modules = _program(tmp_path)
    user = _user(compiler, modules)
    verdict_of = mir_collect.verdict_of

    def failing(source, *args, **kwargs):
        if source.name == "nested":
            raise RuntimeError("probe")
        return verdict_of(source, *args, **kwargs)

    monkeypatch.setattr(mir_collect, "verdict_of", failing)
    heard: list[str] = []
    with activate_compiler(compiler):
        lowered = [(m, compiler._lower_module(compiler._make_codegen(m, None), m, m.name))
                   for m in user]
    analyzed, _held = compiler.mir_verdicts(lowered, certify_storage=False,
                                            on_failure=heard.append)
    rows = analyzed["main"].verdicts
    failed = [v for v in rows if v.name == "nested"]
    assert len(failed) == 1 and failed[0].status is MIRVerdictStatus.UNCOVERED
    assert "probe" in (failed[0].reason or "") and heard
    assert any(v.name == "main" for v in rows)


def test_a_contained_mir_workspace_failure_keeps_every_bodys_row(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The workspace failing costs every verdict, not the rows: each body is
    # uncovered for that failure, as a run with MIR says.
    compiler, modules = _program(tmp_path)
    user = _user(compiler, modules)
    with activate_compiler(compiler):
        lowered = [(m, compiler._lower_module(compiler._make_codegen(m, None), m, m.name))
                   for m in user]
    ran, _held = compiler.mir_verdicts(lowered, certify_storage=False)

    def failing(*_args, **_kwargs):
        raise RuntimeError("probe")

    monkeypatch.setattr(compiler_module, "analyze_call_workspace", failing)
    heard: list[str] = []
    analyzed, held = compiler.mir_verdicts(lowered, certify_storage=False,
                                           on_failure=heard.append)
    assert heard and held == []
    assert analyzed.keys() == ran.keys()
    for name, module in analyzed.items():
        assert ([v.name for v in module.verdicts]
                == [v.name for v in ran[name].verdicts])
        assert all(v.status is MIRVerdictStatus.UNCOVERED
                   and "probe" in (v.reason or "") for v in module.verdicts)
        assert ([id(k) for k in module.by_source.keys()]
                == [id(k) for k in ran[name].by_source.keys()])


_GENERIC_CLASS_DEFAULT = """\
from tpy import int32


class G[T]:
    x: T

    def __init__(self, x: T, y: int32 = 3) -> None:
        self.x = x


print(G[int32](1).x)
"""


def test_a_missing_default_is_an_internal_error(
        tmp_path: Path) -> None:
    # A default's use is recorded: one lowering skipped is caught at print.
    entry = tmp_path / "main.py"
    entry.write_text(_GENERIC_CLASS_DEFAULT)
    compiler, modules = _program(tmp_path, entry)

    def drop(compiler: Compiler, lowered: list):
        for module, low in lowered:
            if module.name == "main":
                object.__setattr__(low, "sealed", False)
                for landing in list(low.defaults):
                    del low.defaults[landing]
                low.sealed = True
        return {}, []

    with pytest.raises(CodeGenError, match="internal error: .*printed with no lowered value"):
        compiler.emit_program(modules, mir=drop)


def test_frame_holders_qualify_a_type_a_frame_field_hides(tmp_path: Path) -> None:
    # A parameter `P` is a field of the frame and hides the class `P` in the
    # struct: the pending return and the pointer slots holding a `P` spell
    # it qualified. (The frames' `__poll__` and `P* p` stay bare,
    # BUGS.md#frame-field-shadows-type-outside-holders, so this is not built.)
    entry = tmp_path / "main.py"
    entry.write_text(
        "import asyncio\n"
        "from tpy import int32, Own\n"
        "class P:\n"
        "    v: int32\n"
        "    def __init__(self, v: int32) -> None:\n"
        "        self.v = v\n"
        "def mk(v: int32) -> Own[P]:\n"
        "    return P(v)\n"
        "async def value(k: int32) -> int32:\n"
        "    return k\n"
        "async def fin(P: int32) -> Own[P]:\n"
        "    try:\n"
        "        await value(P)\n"
        "        return mk(P)\n"
        "    finally:\n"
        "        await value(P)\n"
        "async def slot(P: int32) -> int32:\n"
        "    p = mk(P)\n"
        "    await value(P)\n"
        "    p = mk(P + 1)\n"
        "    await value(P)\n"
        "    return p.v\n"
        "async def run() -> None:\n"
        "    print((await fin(1)).v, await slot(2))\n"
        "asyncio.run(run())\n")
    compiler, modules = _program(tmp_path, entry)
    emission = compiler.emit_program(modules)
    hpp = next(m for m in emission.modules if m.compiled.is_entry_point).sources.hpp
    assert "    ::tpyapp::main::P __finally_ret_0;" in hpp, hpp
    assert "    std::optional<::tpyapp::main::P> __ptr_slot_f0;" in hpp, hpp
    assert "    std::optional<P> " not in hpp, hpp


def test_the_glue_prints_off_the_tree_lowering_saw(tmp_path: Path) -> None:
    # The extension glue is printed off the module tree its lowering kept,
    # not the compiled module's live one.
    entry = tmp_path / "ext.py"
    entry.write_text(_EXT)
    compiler, modules = _program(tmp_path, entry)
    baseline = next(m for m in compiler.emit_program(modules).modules
                    if m.compiled.is_entry_point).sources.ext_glue
    compiler, modules = _program(tmp_path, entry)

    def swap_tree(compiler: Compiler, lowered: list):
        ext = next(m for m, _low in lowered if m.is_entry_point)
        ext.ast = next(m for m, _low in lowered if not m.is_entry_point).ast
        return {}, []

    emission = compiler.emit_program(modules, mir=swap_tree)
    glue = next(m for m in emission.modules
                if m.compiled.is_entry_point).sources.ext_glue
    assert baseline is not None and "PyInit_ext" in baseline
    assert glue == baseline


@pytest.mark.parametrize("cpp,names", [
    ("std::optional<std::vector<Tree>>", {"std", "Tree"}),
    ("::tpyapp::main::CM<__gen_inner, Num>*", {"__gen_inner", "Num"}),
    ("::tpy::frame_slot<Café>", {"Café"}),
    ("std::array<int32_t, 3>", {"std", "int32_t"}),
])
def test_a_holder_spelling_names_what_it_looks_up(cpp: str, names: set) -> None:
    # The names a frame member could hide: every identifier, Unicode ones
    # included, that no `::` qualifies.
    assert gen_async._unqualified_names(cpp) == names
