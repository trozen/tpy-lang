"""Tests for `tpyc --explain-send` / `--explain-sync` and `--explain-fact` /
`--dump-facts` (tpyc/explain.py).

Drives the real path -- parse the type string through the entry module's
TypeResolver, walk, render -- via the in-process Compiler, covering the
holds branch, the chain branch, and the unresolvable-type error branch;
the fact tools through the fact log and through the CLI's argument rules."""
import sys
from pathlib import Path

import pytest

from . import get_lib_dir
from .cli import main_tpy, main_tpyc
from .compiler import Compiler
from .diagnostics import SemanticError
from .explain import _display_qname, explain_facts, explain_send_sync
from .facts import FactLog

_STDLIB_DIRS = [get_lib_dir() / "tpy"]

_PROG = """\
from tpy import int32, Ptr


class Order:
    handler: Ptr[int32]

    def __init__(self, h: Ptr[int32]) -> None:
        self.handler = h


def main() -> None:
    print("ok")


main()
"""


def _compile():
    compiler = Compiler.from_source(_PROG, lib_dirs=_STDLIB_DIRS)
    return compiler.compile(), compiler


def test_explain_send_holds(capsys):
    modules, compiler = _compile()
    rc = explain_send_sync(modules, compiler, "int32", send=True)
    assert rc == 0
    assert capsys.readouterr().out.strip() == "int32 is Send"


def test_explain_send_chain(capsys):
    modules, compiler = _compile()
    rc = explain_send_sync(modules, compiler, "list[Order]", send=True)
    assert rc == 0
    out = capsys.readouterr().out
    assert "list[Order] is not Send" in out
    assert "field 'handler: Ptr[int32]' is not Send (raw pointer" in out


def test_explain_sync_mutable_container(capsys):
    modules, compiler = _compile()
    rc = explain_send_sync(modules, compiler, "list[int32]", send=False)
    assert rc == 0
    assert "list[int32] is not Sync (mutable container" in capsys.readouterr().out


def test_explain_unknown_type_errors(capsys):
    modules, compiler = _compile()
    rc = explain_send_sync(modules, compiler, "Nonexistent", send=True)
    assert rc == 1
    assert "cannot resolve type 'Nonexistent'" in capsys.readouterr().err


_FORWARD_NOCOPY = """\
from tpy import nocopy, Own, copy


@nocopy
class Res:
    def __init__(self, v: int) -> None:
        self.v = v


class A:
    def __init__(self, b: Own["B"]) -> None:
        self.b = b


class B:
    def __init__(self, r: Own[Res]) -> None:
        self.r = r


def main() -> None:
    a = A(B(Res(1)))
    c = copy(a)
    print(c.b.r.v)


main()
"""


def _logged(source: str) -> Compiler:
    """A compile of `source` with the fact log on; a compile error is
    swallowed (the log keeps what was published before it)."""
    compiler = Compiler.from_source(source, lib_dirs=_STDLIB_DIRS)
    compiler.facts.log = FactLog()
    try:
        compiler.compile()
    except SemanticError:
        pass
    return compiler


def test_explain_fact_on_failed_compile(capsys):
    """`--explain-fact` reads the fact log, so it explains the facts of a
    compile that stopped at an error -- here the copy refusal itself."""
    compiler = _logged(_FORWARD_NOCOPY)
    assert explain_facts(compiler, "main.A.nocopy", None) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("record.nocopy main.A = true")
    assert "published at types[main] by sema.record_traits" in out[0]
    assert out[1:] == [
        "  A is not copyable",
        "  +-- field 'b: B'",
        "      +-- field 'r: Res' is not copyable (declared @nocopy at <stdin>:5)",
    ]
    assert explain_facts(compiler, None, "main.*.send") == 0
    lines = capsys.readouterr().out.splitlines()
    assert {line.split(" = ")[0] for line in lines} == {
        "record.send main.Res", "record.send main.A", "record.send main.B"}
    assert explain_facts(compiler, None, "seals") == 0
    assert "types[main]" in capsys.readouterr().out.split()


_NOT_SEND = """\
from tpy import int32, Ptr, nosend


class Raw:
    def __init__(self, p: Ptr[int32]) -> None:
        self.p = p


class Holds:
    def __init__(self, r: Raw) -> None:
        self.r = r


@nosend
class Marked:
    x: int


print("ok")
"""


def test_explain_fact_send_sync_chain(capsys):
    """A record that is not Send / Sync: the publish line, then the chain
    `--explain-send` prints, its first line included (for a leaf such as
    `@nosend` that line is the whole reason)."""
    compiler = _logged(_NOT_SEND)
    assert explain_facts(compiler, "main.Holds.send", None) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("record.send main.Holds = false")
    assert out[1:] == [
        "  Holds is not Send",
        "  +-- field 'r: Raw'",
        "      +-- field 'p: Ptr[int32]' is not Send (raw pointer, no ownership guarantee)",
    ]
    assert explain_facts(compiler, "main.Holds.sync", None) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("record.sync main.Holds = false")
    assert out[1] == "  Holds is not Sync"
    assert explain_facts(compiler, "main.Marked.send", None) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[1:] == ["  Marked is not Send (marked @nosend)"]


_FAILED_DECLARATION = """\
from tpy import Own, nocopy


@nocopy
class Res:
    def __init__(self, v: int) -> None:
        self.v = v


class Failed(Exception):
    def __init__(self, m: Own["Mid"]) -> None:
        self.m = m


class Mid:
    def __init__(self, r: Own[Res]) -> None:
        self.r = r


print("unreached")
"""


def test_explain_fact_after_failed_declarations(capsys):
    """The compile stops at a check of the module's declarations, before
    the compiler keeps the module's analyzer: the chain still renders."""
    compiler = _logged(_FAILED_DECLARATION)
    entry = next(m for m in compiler.modules.values() if m.is_entry_point)
    assert entry.analyzer is None
    assert explain_facts(compiler, "main.Failed.nocopy", None) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("record.nocopy main.Failed = true")
    assert out[1:] == [
        "  Failed is not copyable",
        "  +-- field 'm: Mid'",
        "      +-- field 'r: Res' is not copyable (declared @nocopy at <stdin>:5)",
    ]


_HELLO = """\
class Point:
    def __init__(self, x: int) -> None:
        self.x = x


print(Point(1).x)
"""


def _cli(monkeypatch, capsys, main, argv: list[str]) -> tuple[int, str, str]:
    monkeypatch.setattr(sys, "argv", argv)
    try:
        rc = main()
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else 1
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


def test_dump_facts_lists_user_modules(tmp_path: Path, monkeypatch, capsys):
    """`--dump-facts`, before or after the input file, lists the user's
    modules' facts; `--dump-facts-filter GLOB` (either spelling) the facts
    matching GLOB, and `--dump-facts-filter seals` the seals."""
    prog = tmp_path / "prog.py"
    prog.write_text(_HELLO)
    monkeypatch.chdir(tmp_path)
    for argv in (["tpyc", "--dump-facts", str(prog)], ["tpyc", str(prog), "--dump-facts"]):
        rc, out, _ = _cli(monkeypatch, capsys, main_tpyc, argv)
        assert rc == 0
        lines = out.splitlines()
        assert "record.send prog.Point = true   (published at types[prog] by sema.record_traits)" in lines
        assert all(" prog" in line for line in lines), lines
    for argv in (["tpyc", "--dump-facts-filter=*.Point.nocopy", str(prog)],
                 ["tpyc", "--dump-facts-filter", "*.Point.nocopy", str(prog)]):
        rc, out, _ = _cli(monkeypatch, capsys, main_tpyc, argv)
        assert rc == 0 and out.splitlines() == [
            "record.nocopy prog.Point = false   (published at types[prog] by sema.record_traits)"]
    rc, out, _ = _cli(monkeypatch, capsys, main_tpyc,
                      ["tpyc", "--dump-facts-filter=seals", str(prog)])
    assert rc == 0 and "types[prog]" in out.splitlines() and "workspace" in out.splitlines()


_NESTED_PLUS = """\
def outer() -> int:
    def plus(x: int) -> int:
        return x + 1
    return plus(1)


def other() -> int:
    def plus(x: int) -> int:
        return x + 2
    return plus(2)


class C:
    def m(self) -> int:
        def plus(x: int) -> int:
            return x
        return plus(3)


print(outer(), other(), C().m())
"""


def test_dump_facts_names_nested_defs(tmp_path: Path, monkeypatch, capsys):
    """A nested def's fact is listed with the user's modules, under its
    enclosing function (and class): two nested `plus` stay apart."""
    prog = tmp_path / "prog.py"
    prog.write_text(_NESTED_PLUS)
    monkeypatch.chdir(tmp_path)
    rc, out, _ = _cli(monkeypatch, capsys, main_tpyc, ["tpyc", "--dump-facts", str(prog)])
    assert rc == 0
    nested = [line.split(" = ")[0] for line in out.splitlines() if ".plus " in line]
    assert nested == ["tpyfunction.body_yields prog.C.m.plus",
                      "tpyfunction.body_yields prog.outer.plus",
                      "tpyfunction.body_yields prog.other.plus",
                      "function.may_interrupt prog.C.m.plus",
                      "function.may_interrupt prog.outer.plus",
                      "function.may_interrupt prog.other.plus"], out


_DEF_FACTS = """\
from typing import Iterator
from tpy import int32, auto_readonly, dispatch


class Box:
    items: list[int32]

    def __init__(self, n: int32) -> None:
        self.items = [n]

    def __iter__(self) -> Iterator[int32]:
        return iter(self.items)

    @auto_readonly
    def get(self) -> list[int32]:
        return self.items

    def gen(self) -> Iterator[int32]:
        def inner() -> int32:
            return 1
        yield inner()


@dispatch
def f(x: int32) -> int32:
    return x


@dispatch
def f(x: str) -> str:
    return x


print(f(1))
"""


def test_explain_fact_names_a_def(tmp_path: Path, monkeypatch, capsys):
    """A def's own fact (`body_yields`) names it by module, lexical owner
    and name; defs sharing that name (`@dispatch` variants, an expansion's
    clones) add their line, and an index when they share it too, and the
    shared name explains them all."""
    (tmp_path / "main.py").write_text(_DEF_FACTS)
    monkeypatch.chdir(tmp_path)
    rc, out, err = _cli(monkeypatch, capsys, main_tpyc,
                        ["tpyc", "--dump-facts", "main.py"])
    assert rc == 0, err
    subjects = [line.split(" = ")[0].split(" ", 1)[1]
                for line in out.splitlines() if "body_yields" in line]
    assert subjects == ["main.Box.__init__", "main.Box.__iter__",
                        "main.Box.get@15#1", "main.Box.get@15#2",
                        "main.Box.gen", "main.Box.gen.inner",
                        "main.f@25", "main.f@30", "main.__tpy_init"], out
    for subject, values in (("main.Box.__iter__", ["false"]),
                            ("main.Box.gen", ["true"]),
                            ("main.Box.gen.inner", ["false"]),
                            ("main.f", ["false", "false"]),
                            ("main.f@30", ["false"])):
        rc, out, err = _cli(monkeypatch, capsys, main_tpyc,
                            ["tpyc", "--explain-fact",
                             f"{subject}.body_yields", "main.py"])
        assert rc == 0, (subject, err)
        assert [line.split(" = ")[1].split()[0]
                for line in out.splitlines()] == values, (subject, out)


_SEAL_NAMES = """\
from enum import Enum
from tpy import int32


class E(Enum):
    A = 1

    def code(self) -> int32:
        return 3


def outer() -> int32:
    if False:
        def inner() -> int32:
            return 7
        return inner()
    return 3


print(E.A.code(), outer())
"""


def test_explain_fact_names_defs_as_the_seal_met_them(
        tmp_path: Path, monkeypatch, capsys):
    """A def is named as the `expanded` seal's walk met it: a def nested
    under a branch pruned later, the synthetic module-statement carrier
    (queryable by that name) and an enum's method by the enum's name."""
    (tmp_path / "main.py").write_text(_SEAL_NAMES)
    monkeypatch.chdir(tmp_path)
    rc, out, err = _cli(monkeypatch, capsys, main_tpyc,
                        ["tpyc", "--dump-facts", "main.py"])
    assert rc == 0, err
    subjects = [line.split(" = ")[0].split(" ", 1)[1]
                for line in out.splitlines() if "body_yields" in line]
    assert subjects == ["main.E.code", "main.outer", "main.outer.inner",
                        "main.__tpy_init"], out
    for subject in ("main.E.code", "main.outer.inner", "main.__tpy_init"):
        rc, out, err = _cli(monkeypatch, capsys, main_tpyc,
                            ["tpyc", "--explain-fact",
                             f"{subject}.body_yields", "main.py"])
        assert rc == 0, (subject, err)
        assert out.split(" = ")[0].endswith(f" {subject}"), (subject, out)


_CARRIERS = """\
from typing import Final
from dataclasses import dataclass
from tpy import int32

PAIR: Final[tuple[int32, int32]] = (1, 2)


@dataclass
class C:
    x: int32 = 4

    def m(self) -> int32:
        return sum(v for v in [self.x])


def outer() -> int32:
    def inner() -> int32:
        return sum(w for w in [1, 2])
    return inner() + sum(u for u in [3])


print(PAIR[0], C().m(), outer(), sum(t for t in [6]))
"""


def test_explain_fact_names_carriers_and_generator_expressions(
        tmp_path: Path, monkeypatch, capsys):
    """A field default's carrier is named by its class and field; a
    generator expression's function under the def it is written in, and
    its function facts by that same name -- each queryable by it."""
    (tmp_path / "main.py").write_text(_CARRIERS)
    monkeypatch.chdir(tmp_path)
    rc, out, err = _cli(monkeypatch, capsys, main_tpyc,
                        ["tpyc", "--dump-facts", "main.py"])
    assert rc == 0, err
    subjects = [line.split(" = ")[0].split(" ", 1)[1]
                for line in out.splitlines() if "body_yields" in line]
    assert subjects == ["main.C.x", "main.C.__init__", "main.C.m",
                        "main.C.__eq__", "main.C.__repr__", "main.outer",
                        "main.outer.inner", "main.__tpy_init",
                        "main.__genexpr_module_1",
                        "main.C.m.__genexpr_m_2",
                        "main.outer.inner.__genexpr_inner_3",
                        "main.outer.__genexpr_outer_4"], out
    genexprs = ("main.__genexpr_module_1", "main.C.m.__genexpr_m_2",
                "main.outer.inner.__genexpr_inner_3",
                "main.outer.__genexpr_outer_4")
    for subject in genexprs:
        spelled = {line.split(" = ")[0].split(" ", 1)[0]
                   for line in out.splitlines()
                   if line.split(" = ")[0].endswith(f" {subject}")}
        assert spelled == {"tpyfunction.body_yields", "function.may_interrupt",
                           "function.frame_close_runs_user_code"}, (subject, out)
    assert "__genexpr" not in "".join(
        line for line in out.splitlines()
        if not any(line.split(" = ")[0].endswith(f" {g}") for g in genexprs)), out
    for subject, value in (("main.C.x", "false"),
                           ("main.__genexpr_module_1", "true"),
                           ("main.C.m.__genexpr_m_2", "true"),
                           ("main.outer.inner.__genexpr_inner_3", "true"),
                           ("main.outer.__genexpr_outer_4", "true")):
        rc, out, err = _cli(monkeypatch, capsys, main_tpyc,
                            ["tpyc", "--explain-fact",
                             f"{subject}.body_yields", "main.py"])
        assert rc == 0, (subject, err)
        assert out.split(" = ")[0].endswith(f" {subject}"), (subject, out)
        assert out.split(" = ")[1].split()[0] == value, (subject, out)


def test_lowering_carriers_are_named_by_what_they_carry(tmp_path: Path):
    """The carriers lowering builds are named as sema's are: a `Final`'s
    by the module (`__tpy_const`), a field default's by class and field."""
    (tmp_path / "main.py").write_text(_CARRIERS)
    compiler = Compiler(tmp_path / "main.py", lib_dirs=_STDLIB_DIRS)
    modules = compiler.compile()
    seen = len(compiler.def_names)
    compiler.emit_program([m for m in modules if compiler.is_user_module(m)])
    lowered = [name for module, name in list(compiler.def_names.values())[seen:]
               if module == "__main__"]
    assert sorted(set(lowered)) == ["C.x", "__tpy_const"], lowered


def test_dump_facts_leaves_program_arguments(tmp_path: Path, monkeypatch, capsys):
    """`--dump-facts` after `--` (tpyc) or after the program file (tpy) is
    the program's argument, not a compiler option: in a compile that does not
    run the program, it is refused as an unused program argument."""
    prog = tmp_path / "prog.py"
    prog.write_text(_HELLO)
    monkeypatch.chdir(tmp_path)
    for main, argv in ((main_tpyc, ["tpyc", "--dump-code", str(prog), "--", "--dump-facts"]),
                       (main_tpy, ["tpy", "--dump-code", str(prog), "--dump-facts"])):
        rc, out, err = _cli(monkeypatch, capsys, main, argv)
        assert rc != 0 and "unrecognized arguments: --dump-facts" in err
        assert "record." not in out


def test_dump_facts_with_inline_source(tmp_path: Path, monkeypatch, capsys):
    """`tpy --dump-facts -c CMD` audits the inline program instead of running
    it."""
    monkeypatch.chdir(tmp_path)
    rc, out, err = _cli(monkeypatch, capsys, main_tpy,
                        ["tpy", "--dump-facts", "-c", "print(1)"])
    assert rc == 0, err
    assert "module.has_runtime_init main = true   (published at workspace by compiler)" in out.splitlines()


_DECLARED_HOLDER = """\
from tpy import nocopy, Own, copy


@nocopy
class R:
    def __init__(self, x: int) -> None:
        self.x = x


@nocopy
class H:
    def __init__(self, r: Own[R]) -> None:
        self.r = r


def main() -> None:
    h = H(R(1))
    c = copy(h)
    print(c.r.x)


main()
"""


def test_copy_refusal_and_explain_name_one_cause(capsys):
    """One nocopy cause walk: for a @nocopy holder with a @nocopy field, the
    copy refusal and `--explain-fact` name the same first cause."""
    compiler = Compiler.from_source(_DECLARED_HOLDER, lib_dirs=_STDLIB_DIRS)
    compiler.facts.log = FactLog()
    with pytest.raises(SemanticError,
                       match=r"non-copyable type 'H' \(field 'r' has non-copyable type 'R'\)"):
        compiler.compile()
    assert explain_facts(compiler, "main.H.nocopy", None) == 0
    assert capsys.readouterr().out.splitlines()[1:] == [
        "  H is not copyable",
        "  +-- field 'r: R' is not copyable (declared @nocopy at <stdin>:5)",
    ]


_CYCLE_A = """\
from tpy import Own, Send, nocopy
import b


@nocopy
class Res:
    v: int


class A(Send):
    def __init__(self, x: Own["b.B"], r: Own[Res]) -> None:
        self.x = x
        self.r = r


def run() -> None:
    print(1)
"""

_CYCLE_B = """\
import a


class B:
    def __init__(self, v: int) -> None:
        self.v = v


def f() -> None:
    a.run()
"""


def test_explain_fact_keeps_the_diagnostic_of_a_failed_cycle(
        tmp_path: Path, monkeypatch, capsys):
    """An import-cycle member's declarations fail before its peer is
    solved: `--explain-fact` prints the published fact and the causes it can
    walk, says which peer fact it could not read, and the compile still
    reports its own error."""
    (tmp_path / "a.py").write_text(_CYCLE_A)
    (tmp_path / "b.py").write_text(_CYCLE_B)
    (tmp_path / "main.py").write_text("import a\na.run()\n")
    monkeypatch.chdir(tmp_path)
    rc, out, err = _cli(monkeypatch, capsys, main_tpyc,
                        ["tpyc", "--explain-fact", "a.A.nocopy", "main.py"])
    assert rc == 1
    assert "declares Send but field 'x: B' is not Send" in err
    assert "Internal error" not in err + out
    assert out.splitlines() == [
        "record.nocopy a.A = true   (published at types[a] by sema.record_traits)",
        "  A is not copyable",
        "  +-- field 'r: Res' is not copyable (declared @nocopy at a.py:6)",
        "  (not walked: the nocopy fact of 'B' was never published)",
    ]


def _deep_chain(tail: list[str]) -> str:
    """R400 holds R399 ... holds R0, which is declared @nocopy; then `tail`."""
    lines = ["from tpy import copy, nocopy", "", "", "@nocopy", "class R0:", "    x: int"]
    for i in range(1, 401):
        lines += ["", "", f"class R{i}:", f"    f0: R{i - 1}"]
    return "\n".join(lines + ["", ""] + tail + [""])


def test_explain_fact_deep_and_shared_chains(capsys):
    """The full chain is walked without recursion: 400 records deep, and a
    record reached through two fields is expanded once. Publishing the
    facts reads only each record's first cause."""
    compiler = _logged(_deep_chain(
        ["class Two:", "    a: R2", "    b: R2", "", "", "print(1)"]))
    assert explain_facts(compiler, "main.R400.nocopy", None) == 0
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 402
    assert out[-1].endswith("+-- field 'f0: R0' is not copyable (declared @nocopy at <stdin>:5)")
    assert explain_facts(compiler, "main.Two.nocopy", None) == 0
    assert capsys.readouterr().out.splitlines()[1:] == [
        "  Two is not copyable",
        "  +-- field 'a: R2'",
        "      +-- field 'f0: R1'",
        "          +-- field 'f0: R0' is not copyable (declared @nocopy at <stdin>:5)",
        "  +-- field 'b: R2' (shown above)",
    ]


def test_copy_refusal_names_the_first_cause_of_a_deep_chain():
    """The copy refusal names the first cause one level down, however deep
    the chain to the @nocopy declaration."""
    compiler = Compiler.from_source(
        _deep_chain(["def f(a: R400) -> None:", "    b = copy(a)", "    print(b.f0)"]),
        lib_dirs=_STDLIB_DIRS)
    with pytest.raises(SemanticError, match=(
            r"Cannot copy non-copyable type 'R400' \(field 'f0' has "
            r"non-copyable type 'R399'\)")):
        compiler.compile()


def test_explain_send_fact_of_a_deep_chain_on_a_failed_compile(capsys):
    """The Send chain is walked without recursion too: 400 records deep on a
    compile that then stops at an unrelated error, which it does not
    replace."""
    lines = ["from typing import Protocol", "from tpy import Ptr, int32", "", "",
             "class R0:", "    item: Ptr[int32]"]
    for i in range(1, 401):
        lines += ["", "", f"class R{i}:", f"    item: R{i - 1}"]
    lines += ["", "", "class P(Protocol):", "    def missing(self) -> int32: ...",
              "", "", "class Broken(P):", "    pass", ""]
    compiler = Compiler.from_source("\n".join(lines), lib_dirs=_STDLIB_DIRS)
    compiler.facts.log = FactLog()
    with pytest.raises(SemanticError, match="does not conform to protocol 'P'"):
        compiler.compile()
    assert explain_facts(compiler, "main.R400.send", None) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("record.send main.R400 = false")
    assert len(out) == 403
    assert out[-1].endswith(
        "+-- field 'item: Ptr[int32]' is not Send (raw pointer, no ownership guarantee)")


_CYCLE_TUPLE_A = """\
from tpy import Own, Send, Ptr, nocopy, int32
import b


@nocopy
class R:
    n: int


class A(Send):
    def __init__(self, p: Ptr[int32], pair: Own[tuple["b.B", R]]) -> None:
        self.p = p
        self.pair = pair


def run() -> None:
    print(1)
"""


def _failed_cycle(tmp_path: Path, monkeypatch, capsys, a_source: str,
                  fact: str) -> list[str]:
    (tmp_path / "a.py").write_text(a_source)
    (tmp_path / "b.py").write_text(_CYCLE_B)
    (tmp_path / "main.py").write_text("import a\na.run()\n")
    monkeypatch.chdir(tmp_path)
    rc, out, err = _cli(monkeypatch, capsys, main_tpyc,
                        ["tpyc", "--explain-fact", fact, "main.py"])
    assert rc == 1
    assert "declares Send but field 'p: Ptr[int32]' is not Send" in err
    assert "Internal error" not in err + out
    return out.splitlines()


def test_explain_fact_failed_cycle_walks_tuple_elements(tmp_path: Path, monkeypatch, capsys):
    """A tuple holding a peer whose fact was never published is walked per
    element: the published @nocopy element is shown, the peer is named as
    not walked."""
    assert _failed_cycle(tmp_path, monkeypatch, capsys, _CYCLE_TUPLE_A, "a.A.nocopy") == [
        "record.nocopy a.A = true   (published at types[a] by sema.record_traits)",
        "  A is not copyable",
        "  +-- field 'pair: tuple[B, R]'",
        "      +-- element 1: R is not copyable (declared @nocopy at a.py:6)",
        "  (not walked: the nocopy fact of 'B' was never published)",
    ]


def test_explain_fact_failed_cycle_send_peer_not_a_verdict(tmp_path: Path, monkeypatch, capsys):
    """A peer whose Send fact was never published is not shown as "not
    Send" -- neither directly nor through the tuple holding it."""
    source = _CYCLE_TUPLE_A.replace(
        'pair: Own[tuple["b.B", R]]) -> None:\n        self.p = p\n        self.pair = pair',
        'x: Own["b.B"]) -> None:\n        self.p = p\n        self.x = x')
    for a_source in (source, _CYCLE_TUPLE_A):
        assert _failed_cycle(tmp_path, monkeypatch, capsys, a_source, "a.A.send") == [
            "record.send a.A = false   (published at types[a] by sema.record_traits)",
            "  A is not Send",
            "  +-- field 'p: Ptr[int32]' is not Send (raw pointer, no ownership guarantee)",
            "  (not walked: the send fact of 'B' was never published)",
        ]


_RECURSIVE = """\
from tpy import Own, nocopy


@nocopy
class Res:
    n: int


class Node:
    def __init__(self, r: Own[Res], nxt: Own["Node | None"]) -> None:
        self.r = r
        self.nxt = nxt


print(1)
"""


def test_explain_fact_recursive_record(capsys):
    """A record holding itself: the back edge is not walked again."""
    compiler = _logged(_RECURSIVE)
    assert explain_facts(compiler, "main.Node.nocopy", None) == 0
    assert capsys.readouterr().out.splitlines()[1:] == [
        "  Node is not copyable",
        "  +-- field 'r: Res' is not copyable (declared @nocopy at <stdin>:5)",
    ]


def test_old_dump_facts_glob_spelling_is_refused(tmp_path: Path, monkeypatch, capsys):
    """`--dump-facts` takes no value; the filter is `--dump-facts-filter`."""
    prog = tmp_path / "prog.py"
    prog.write_text(_HELLO)
    monkeypatch.chdir(tmp_path)
    rc, out, err = _cli(monkeypatch, capsys, main_tpyc,
                        ["tpyc", "--dump-facts=*.Point.nocopy", str(prog)])
    assert rc == 2 and out == ""
    assert "--dump-facts: ignored explicit argument '*.Point.nocopy'" in err


def test_fact_flags_refuse_incompatible_combinations(tmp_path: Path, monkeypatch, capsys):
    """`--dump-facts` / `--explain-fact` never build or run the program, and
    `--explain-fact` with a dump is refused rather than one of them dropped."""
    prog = tmp_path / "prog.py"
    prog.write_text(_HELLO)
    monkeypatch.chdir(tmp_path)
    for argv, message in (
            (["tpyc", "--dump-facts", "-b", str(prog)], "cannot be combined with --build or --exec"),
            (["tpyc", "--dump-facts", "--exec", str(prog)], "cannot be combined with --build or --exec"),
            (["tpyc", "--explain-fact", "prog.Point.send", "-b", str(prog)],
             "cannot be combined with --build or --exec"),
            (["tpyc", "--explain-fact", "prog.Point.send", "--dump-facts", str(prog)],
             "--explain-fact cannot be combined with --dump-facts"),
            (["tpyc", "--explain-fact", "prog.Point.send", "--dump-facts-filter=seals", str(prog)],
             "--explain-fact cannot be combined with --dump-facts")):
        rc, out, err = _cli(monkeypatch, capsys, main_tpyc, argv)
        assert rc == 2 and out == "", argv
        assert message in err, (argv, err)


def test_fact_subject_keeps_a_module_named_like_main() -> None:
    """Only the entry module's own `__main__` prefix is spelled by its file;
    a module whose name merely starts with it keeps its name."""
    assert _display_qname("__main__.A", "entry") == "entry.A"
    assert _display_qname("__main__", "entry") == "entry"
    assert _display_qname("__main__helper.A", "entry") == "__main__helper.A"


_TWO_HOP_CYCLE = """\
from tpy import int32, Own, Ptr


class Node:
    def __init__(self, p: Ptr[int32], nxt: Own["Wrap | None"]) -> None:
        self.p = p
        self.nxt = nxt


class Wrap:
    def __init__(self, n: Own["Node"]) -> None:
        self.n = n


print(1)
"""


def test_explain_send_drops_a_two_hop_cycle(capsys):
    """A part whose only cause is a cycle back to the type being explained
    is left out with every part holding it, not printed as a leaf: `Node`
    is not Send through its pointer, and `nxt` leads back to `Node`."""
    compiler = Compiler.from_source(_TWO_HOP_CYCLE, lib_dirs=_STDLIB_DIRS)
    modules = compiler.compile()
    assert explain_send_sync(modules, compiler, "Node", send=True) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Node is not Send",
        "+-- field 'p: Ptr[int32]' is not Send (raw pointer, no ownership guarantee)",
    ]


_CYCLE_COND_A = """\
from tpy import Own, Ptr, int32, unsafe_send
import b


@unsafe_send(if_params_send=True)
class Cond[T]:
    def __init__(self, v: Own[T]) -> None:
        self.v = v


class A:
    def __init__(self, p: Ptr[int32], c: Own[Cond["b.B"]]) -> None:
        self.p = p
        self.c = c


def run() -> None:
    print(1)
"""

_CYCLE_CONTAINER_A = """\
from tpy import Own, Ptr, int32
import b


class A:
    def __init__(self, p: Ptr[int32], c: Own[dict[int32, "b.B"]]) -> None:
        self.p = p
        self.c = c


def run() -> None:
    print(1)
"""

# `b` registers `B`, then stops at a registration error before its seal.
_CYCLE_COND_B = """\
import a


class B:
    def __init__(self, v: int) -> None:
        self.v = v


class Later(Earlier):
    pass


class Earlier(Later):
    pass


def f() -> None:
    a.run()
"""


@pytest.mark.parametrize("a_source", [_CYCLE_COND_A, _CYCLE_CONTAINER_A],
                         ids=["conditional_send", "container"])
def test_explain_fact_failed_cycle_conditional_send_peer(
        tmp_path: Path, monkeypatch, capsys, a_source: str):
    """A conditional `@unsafe_send` or a container over a peer whose Send
    fact was never published asks that fact while reading the part: the
    walk leaves the part out and names the peer instead of stopping, and
    the compile keeps its own error."""
    (tmp_path / "a.py").write_text(a_source)
    (tmp_path / "b.py").write_text(_CYCLE_COND_B)
    (tmp_path / "main.py").write_text("import a\na.run()\n")
    monkeypatch.chdir(tmp_path)
    rc, out, err = _cli(monkeypatch, capsys, main_tpyc,
                        ["tpyc", "--explain-fact", "a.A.send", "main.py"])
    assert rc == 1
    assert "Circular inheritance detected" in err
    assert "Internal error" not in err + out and "read before" not in err + out
    assert out.splitlines() == [
        "record.send a.A = false   (published at types[a] by sema.record_traits)",
        "  A is not Send",
        "  +-- field 'p: Ptr[int32]' is not Send (raw pointer, no ownership guarantee)",
        "  (not walked: the send fact of 'B' was never published)",
    ], out


_CYCLE_COND_SYNC_A = """\
from tpy import Own, Ptr, int32, unsafe_sync
import b


@unsafe_sync(if_params_send=True)
class Cond[T]:
    def __init__(self, v: Own[T]) -> None:
        self.v = v


class A:
    def __init__(self, p: Ptr[int32], c: Own[Cond["b.B"]]) -> None:
        self.p = p
        self.c = c


def run() -> None:
    print(1)
"""


def test_explain_fact_failed_cycle_cross_trait_peer(
        tmp_path: Path, monkeypatch, capsys):
    """Explaining Sync, a conditional `@unsafe_sync(if_params_send=True)`
    over a peer asks the peer's Send fact, which was never published: the
    peer is named with the fact the walk missed."""
    (tmp_path / "a.py").write_text(_CYCLE_COND_SYNC_A)
    (tmp_path / "b.py").write_text(_CYCLE_COND_B)
    (tmp_path / "main.py").write_text("import a\na.run()\n")
    monkeypatch.chdir(tmp_path)
    rc, out, err = _cli(monkeypatch, capsys, main_tpyc,
                        ["tpyc", "--explain-fact", "a.A.sync", "main.py"])
    assert rc == 1
    assert "Circular inheritance detected" in err
    assert "Internal error" not in err + out and "read before" not in err + out
    assert out.splitlines() == [
        "record.sync a.A = false   (published at types[a] by sema.record_traits)",
        "  A is not Sync",
        "  +-- field 'p: Ptr[int32]' is not Sync (raw pointer, no ownership guarantee)",
        "  (not walked: the send fact of 'B' was never published)",
    ], out


_NESTED_DELETE = """\
from tpy import int32


class Box:
    n: int32

    def __init__(self) -> None:
        self.n = 1


def a() -> int32:
    item = Box()

    def f() -> int32:
        item: int32 = 1
        del item
        return 2
    return f() + item.n


def b() -> int32:
    count = Box()

    def f() -> int32:
        item: int32 = 1
        del item
        return 2
    return f() + count.n


print(a() + b())
"""


def test_nested_def_may_interrupt_reads_its_own_scope(
        tmp_path: Path, monkeypatch, capsys):
    """A nested def's `may_interrupt` is read off its body in its own scope:
    two identical nested bodies answer alike whatever the enclosing function
    binds under the same name (deleting a local `int32` runs no user code)."""
    (tmp_path / "main.py").write_text(_NESTED_DELETE)
    monkeypatch.chdir(tmp_path)
    rc, out, err = _cli(monkeypatch, capsys, main_tpyc,
                        ["tpyc", "--dump-facts-filter", "*.f.may_interrupt",
                         "main.py"])
    assert rc == 0, err
    lines = [line for line in out.splitlines() if "may_interrupt" in line]
    assert lines == [
        "function.may_interrupt main.a.f = false   (published at bodies[main] by sema.may_interrupt)",
        "function.may_interrupt main.b.f = false   (published at bodies[main] by sema.may_interrupt)",
    ], out


_SAME_NAMED_NESTED = """\
from tpy import int32, auto_readonly


class Box:
    items: list[int32]

    def __init__(self, n: int32) -> None:
        self.items = [n]

    @auto_readonly
    def get(self) -> list[int32]:
        def inner() -> int32:
            return 1
        inner()
        return self.items


def multi(flag: bool) -> int32:
    if flag:
        def h() -> int32:
            return 1
        return h()
    else:
        def h() -> int32:
            return 2
        return h()


print(multi(True), Box(1).get()[0])
"""


def test_nested_def_function_facts_spelled_as_its_def(
        tmp_path: Path, monkeypatch, capsys):
    """A nested def's function facts are spelled as its def's own facts:
    two same-named nested defs by their lines, and the nested defs of an
    `@auto_readonly` pair (one line) by their index too."""
    (tmp_path / "main.py").write_text(_SAME_NAMED_NESTED)
    monkeypatch.chdir(tmp_path)
    rc, out, err = _cli(monkeypatch, capsys, main_tpyc,
                        ["tpyc", "--dump-facts", "main.py"])
    assert rc == 0, err
    spelled = {fact: [line.split(" = ")[0].split(" ", 1)[1]
                      for line in out.splitlines()
                      if line.startswith(fact) and (".h" in line or "inner" in line)]
               for fact in ("tpyfunction.body_yields", "function.may_interrupt")}
    want = ["main.Box.get.inner@12#1", "main.Box.get.inner@12#2",
            "main.multi.h@20", "main.multi.h@24"]
    assert spelled["tpyfunction.body_yields"] == want, out
    assert spelled["function.may_interrupt"] == want, out
    rc, out, err = _cli(monkeypatch, capsys, main_tpyc,
                        ["tpyc", "--explain-fact",
                         "main.multi.h@20.may_interrupt", "main.py"])
    assert rc == 0, err
    assert out.splitlines()[0].startswith(
        "function.may_interrupt main.multi.h@20 = false"), out

def test_seal_listed_after_inheritance_error(tmp_path: Path, monkeypatch, capsys):
    """The `types` seal is the solve itself: an error of the inheritance
    step after it leaves the seal in the listing, beside the facts published
    at it."""
    (tmp_path / "main.py").write_text(
        "from typing import override\n\n\nclass R:\n    @override\n"
        "    def stray(self) -> int:\n        return 1\n\n\nprint(1)\n")
    monkeypatch.chdir(tmp_path)
    rc, out, err = _cli(monkeypatch, capsys, main_tpyc,
                        ["tpyc", "--dump-facts-filter=seals", "main.py"])
    assert rc == 1
    assert "is marked @override but does not override" in err
    assert out.splitlines()[-1] == "types[main]", out



_SKELETON_A = """\
from tpy import Own, Ptr, int32, unsafe_sync
import b


@unsafe_sync(if_params_send=True)
class Cond[T]:
    def __init__(self, v: Own[T]) -> None:
        self.v = v


from tpy import Send


class A(Send):
    def __init__(self, p: Ptr[int32], c: Own[Cond["b.B"]]) -> None:
        self.p = p
        self.c = c


def run() -> None:
    print(1)
"""

_SKELETON_B = """\
import a


class B:
    def __init__(self, v: int) -> None:
        self.v = v


def f() -> None:
    a.run()
"""


def test_explain_fact_skeleton_peer_not_judged(tmp_path: Path, monkeypatch, capsys):
    """A conditional override over an import-cycle peer still a skeleton (no
    TypeDef: its module never registered it) gets no answer from the rule's
    fallback: the peer's unpublished traits are named instead of a verdict."""
    (tmp_path / "a.py").write_text(_SKELETON_A)
    (tmp_path / "b.py").write_text(_SKELETON_B)
    (tmp_path / "main.py").write_text("import a\na.run()\n")
    monkeypatch.chdir(tmp_path)
    rc, out, err = _cli(monkeypatch, capsys, main_tpyc,
                        ["tpyc", "--explain-fact", "a.A.sync", "main.py"])
    assert rc == 1
    assert "lacks" not in out, out
    # The facts the rule read from the fallback: Send through the
    # conditional override, Sync through `Cond`'s field once it fails.
    assert out.splitlines()[-2:] == [
        "  (not walked: the send fact of 'B' was never published)",
        "  (not walked: the sync fact of 'B' was never published)",
    ], out


_BOTH_A = """\
from tpy import Own, Ptr, int32, unsafe_sync
import b


@unsafe_sync(if_params_send=True)
class Cond[T]:
    def __init__(self, v: Own[T]) -> None:
        self.v = v


class A:
    def __init__(self, p: Ptr[int32], c: Own[Cond["b.B"]], direct: Own["b.B"]) -> None:
        self.p = p
        self.c = c
        self.direct = direct


def run() -> None:
    print(1)
"""


def test_explain_fact_names_each_unpublished_fact(tmp_path: Path, monkeypatch, capsys):
    """A field asking a peer's Sync and a conditional override asking its
    Send name both unpublished facts."""
    (tmp_path / "a.py").write_text(_BOTH_A)
    (tmp_path / "b.py").write_text(_CYCLE_COND_B)
    (tmp_path / "main.py").write_text("import a\na.run()\n")
    monkeypatch.chdir(tmp_path)
    rc, out, err = _cli(monkeypatch, capsys, main_tpyc,
                        ["tpyc", "--explain-fact", "a.A.sync", "main.py"])
    assert rc == 1
    assert sorted(out.splitlines()[-2:]) == [
        "  (not walked: the send fact of 'B' was never published)",
        "  (not walked: the sync fact of 'B' was never published)",
    ], out



@pytest.mark.parametrize("probe,fact,tail", [
    ("nested", "a.A.sync", [
        "  +-- field 'p: Ptr[int32]' is not Sync (raw pointer, no ownership guarantee)",
        "  (not walked: the send fact of 'B' was never published)"]),
    ("nocopy", "a.A.nocopy", [
        "  +-- field 'c: Cond[B]' is not copyable (declared @nocopy at a.py:6)",
        "  (not walked: the nocopy fact of 'B' was never published)"]),
    ("nosync", "a.A.sync", [
        "  +-- field 'p: Ptr[int32]' is not Sync (raw pointer, no ownership guarantee)",
        "  +-- field 'c: Cond[B]' is not Sync (marked @nosync)"]),
    # A pointer answers without asking B: its cause stands.
    ("pointer", "a.A.sync", [
        "  +-- field 'c: Cond[Ptr[B]]'",
        "      +-- type parameter 'T' = Ptr[B] is not Sync (the bound also "
        "requires Send, which Ptr[B] lacks)"]),
    # B reached through Wrap's field, not a type argument: still named.
    ("hidden", "a.A.sync", [
        "  (not walked: the send fact of 'B' was never published)",
        "  (not walked: the sync fact of 'B' was never published)"]),
])
def test_explain_fact_skeleton_peer_keeps_causes(
        tmp_path: Path, monkeypatch, capsys, probe: str, fact: str, tail: list[str]):
    """A skeleton peer reached through a nested type argument is named, not
    judged; a declared cause (`@nocopy`, `@nosync`) over the peer stands, and
    no trait the explained rule does not read is listed."""
    (tmp_path / "a.py").write_text(_SKELETON_PROBES[probe])
    (tmp_path / "b.py").write_text(_SKELETON_B)
    (tmp_path / "main.py").write_text("import a\na.run()\n")
    monkeypatch.chdir(tmp_path)
    rc, out, err = _cli(monkeypatch, capsys, main_tpyc,
                        ["tpyc", "--explain-fact", fact, "main.py"])
    assert rc == 1
    assert "lacks" not in out or probe == "pointer", out
    assert out.splitlines()[-2:] == tail, out


_SKELETON_PROBES = {
    "nested": """\
from tpy import Own, Ptr, int32, unsafe_sync
import b


@unsafe_sync(if_params_send=True)
class Cond[T]:
    def __init__(self, v: Own[T]) -> None:
        self.v = v


from tpy import Send


class A(Send):
    def __init__(self, p: Ptr[int32], c: Own[Cond[list["b.B"]]]) -> None:
        self.p = p
        self.c = c


def run() -> None:
    print(1)
""",
    "nocopy": """\
from tpy import Own, Ptr, int32, nocopy
import b


@nocopy
class Cond[T]:
    def __init__(self, v: Own[T]) -> None:
        self.v = v


from tpy import Send


class A(Send):
    def __init__(self, p: Ptr[int32], c: Own[Cond["b.B"]]) -> None:
        self.p = p
        self.c = c


def run() -> None:
    print(1)
""",
    "pointer": """\
from tpy import Own, Ptr, int32, unsafe_sync
import b


@unsafe_sync(if_params_send=True)
class Cond[T]:
    def __init__(self, v: Own[T]) -> None:
        self.v = v


from tpy import Send


class A(Send):
    def __init__(self, p: Ptr[int32], c: Own[Cond[Ptr["b.B"]]]) -> None:
        self.p = p
        self.c = c


def run() -> None:
    print(1)
""",
    "hidden": """\
from tpy import Own, Ptr, int32, unsafe_sync
import b


@unsafe_sync(if_params_send=True)
class Cond[T]:
    def __init__(self, v: Own[T]) -> None:
        self.v = v


class Wrap[T]:
    def __init__(self, peer: Own["b.B"], t: Own[T]) -> None:
        self.peer = peer
        self.t = t

from tpy import Send


class A(Send):
    def __init__(self, p: Ptr[int32], c: Own[Cond[Wrap[int32]]]) -> None:
        self.p = p
        self.c = c


def run() -> None:
    print(1)
""",
    "nosync": """\
from tpy import Own, Ptr, int32, nosync
import b


@nosync
class Cond[T]:
    def __init__(self, v: Own[T]) -> None:
        self.v = v


from tpy import Send


class A(Send):
    def __init__(self, p: Ptr[int32], c: Own[Cond["b.B"]]) -> None:
        self.p = p
        self.c = c


def run() -> None:
    print(1)
""",
}
