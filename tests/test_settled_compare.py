"""The settled-types check (`settled_compare.py`) pinned on its refusing
side: a pin that disagrees, a pin on no literal, a literal with no record."""

from types import MappingProxyType, SimpleNamespace

import pytest

import settled_compare
import settled_compare_thir
from tpyc.identity_map import IdentityMap
from tpyc.parse.nodes import (SourceLocation, TpyBinOp, TpyIntLiteral,
                              TpyTupleLiteral, TpyUnaryOp)
from tpyc.sema import settled as S
from tpyc.sema.landings import Boundary
from tpyc.thir.nodes import THIRLiteral
from tpyc.thir.testutil import _compile, _entry
from tpyc.typesys import (BIGINT, FLOAT32, INT8, INT32, INT64, STR, TupleType)


def _found(source: str, tmp_path) -> list[str]:
    main = tmp_path / "main.py"
    main.write_text(source)
    _compiler, modules = _compile(source)
    entry = _entry(modules)
    entry.path = main
    return [f.what for f in settled_compare.check_module(entry, None)]


def test_pins_parse() -> None:
    pins = settled_compare.parse_pins(
        "x = 1  # tpyc: settled(1: int8) settled(2.5: float & float32)\n"
        "# tpyc: settled(3: undecided)\n"
        "y = 3\n")
    assert pins == {1: [("1", frozenset({"int8"})),
                        ("2.5", frozenset({"float", "float32"}))],
                    3: [("3", frozenset({"undecided"}))]}


def test_agreeing_pin_passes(tmp_path) -> None:
    assert _found("from tpy import int64\n"
                  "def f() -> int64:\n"
                  "    y: int64 = 5  # tpyc: settled(5: int64)\n"
                  "    return y\n", tmp_path) == []


def test_disagreeing_pin_fails(tmp_path) -> None:
    found = _found("from tpy import int64\n"
                   "def f() -> int64:\n"
                   "    y: int64 = 5  # tpyc: settled(5: int8)\n"
                   "    return y\n", tmp_path)
    assert found == ["pinned 5: int8, settled int64"]


def test_pin_on_no_literal_fails(tmp_path) -> None:
    found = _found("def f() -> int:\n"
                   "    return 1  # tpyc: settled(2: int)\n", tmp_path)
    assert found == ["pinned 2: no recorded literal 2 on the line"]


def test_a_dropped_record_fails(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(S, "write", lambda *a, **k: None)
    found = _found("from tpy import int64\n"
                   "def f() -> int64:\n"
                   "    y: int64 = 5\n"
                   "    return y\n", tmp_path)
    assert "no settled type for 5" in found


# Each refusal the check makes, shown failing on an injected error, beside
# the nearest input it must accept.

def _checked(source: str, tmp_path, mutate=None, *,
             lower: bool = False) -> list[str]:
    main = tmp_path / "main.py"
    main.write_text(source)
    compiler, modules = _compile(source)
    entry = _entry(modules)
    entry.path = main
    lowered = next(m.lowered for m in compiler.emit_program(
        modules, keep=lambda _m: True).modules
        if m.compiled is entry) if lower else None
    if mutate is not None:
        mutate(entry.ast.settled_types)
    return [f.what for f in settled_compare.check_module(entry, lowered)]


def _retype(st, value: int, change) -> None:
    """Every published record of the literal `value` passed through
    `change`."""
    for src, recs in st.by_source.items():
        if getattr(src, "value", None) == value:
            st.by_source[src] = [(h, r, p, change(h, r, e))
                                 for h, r, p, e in recs]


_DECL = ("from tpy import int8, int64\n"
         "def take(xs: list[int8 | int64]) -> int:\n"
         "    return len(xs)\n"
         "def f(n: int) -> int64:\n"
         "    y: int64 = 5\n"
         "    print(take([22] * n))\n"
         "    return y\n")


def test_an_undecided_record_passes_only_as_a_union_element(tmp_path) -> None:
    assert _checked(_DECL, tmp_path) == []
    found = _checked(_DECL, tmp_path, lambda st: _retype(
        st, 5, lambda h, r, e: e._replace(type=S.Missing(S.UNDECIDED),
                                          via=e.type)))
    assert found == ["5 settles to no type (undecided, row A)"]


def test_a_fold_root_with_no_type_fails(tmp_path) -> None:
    source = ("from tpy import int64\n"
              "def f() -> int64:\n"
              "    y = int64(2 ** 40)\n"
              "    return y\n")
    assert _checked(source, tmp_path) == []

    def drop(st) -> None:
        for src, recs in st.by_source.items():
            if isinstance(src, TpyBinOp):
                st.by_source[src] = [(h, r, p, e._replace(
                    type=S.Missing("slot tuple"))) for h, r, p, e in recs]
    assert _checked(source, tmp_path, drop) == [
        "TpyBinOp settles to no type (slot tuple, row A'-ctor)"]


def test_a_second_boundary_outside_the_closed_list_fails(tmp_path) -> None:
    def twice(st) -> None:
        for src, recs in st.by_source.items():
            if getattr(src, "value", None) == 5:
                h, r, p, e = recs[0]
                recs.append((src, ("extra", None), p, e))
    found = _checked(_DECL, tmp_path, twice)
    assert found == ["5 has several boundaries: TpyIntLiteral.extra, "
                     "TpyVarDecl.init"]


def test_a_chained_middle_has_two_boundaries(tmp_path) -> None:
    assert _checked("from tpy import int8\n"
                    "def f(a: int, k8: int8) -> bool:\n"
                    "    return a < 6 < k8  # tpyc: settled(6: int & int8)\n",
                    tmp_path) == []


def test_a_record_on_a_folded_default_part_fails(tmp_path) -> None:
    source = ("from tpy import int8\n"
              "def h(x: int8 = int8(3 + 4)) -> int8:\n"
              "    return x\n"
              "def f() -> int8:\n"
              "    return h()\n")
    assert _checked(source, tmp_path) == []

    def stray(st) -> None:
        written = next(iter(st.folded))
        part = written.args[0].left
        st.by_source[part] = [(part, ("extra", None), (), S.Entry(
            part, INT8, "A", S.Kind.CHECK))]
    assert "fold part 3 has a record" in _checked(source, tmp_path, stray)


_ANY = ("from typing import Any, cast\n"
        "from tpy import int8\n"
        "def f(c: bool) -> None:\n"
        "    a: Any = 42\n"
        "    b: Any = cast(int8, 43)\n"
        "    d = Any(-44)\n"
        "    e: list[Any] = [45, 1.5]\n"
        "    g: Any = [46]\n"
        "    print(a, b, d, e, g)\n")


def test_a_literal_boxed_into_any_is_held_to_the_box(tmp_path) -> None:
    assert _checked(_ANY, tmp_path, lower=True) == []
    for value, wrong, built in ((42, INT32, "int"), (43, INT32, "int8"),
                                (45, INT32, "int"), (46, BIGINT, "int32"),
                                (1.5, FLOAT32, "float")):
        found = _checked(_ANY, tmp_path, lambda st: _retype(
            st, value, lambda h, r, e: e._replace(type=wrong)), lower=True)
        assert len(found) == 1 and found[0].endswith(
            f"settles to {wrong}, the lowering builds {built}"), (value, found)


_TUPLE = ("from tpy import int8, int64\n"
          "def f(a: int8) -> None:\n"
          "    ts: list[tuple[int64, int8]] = [(23, a)]\n"
          "    print(ts)\n")


@pytest.mark.parametrize("wrong, what", [
    (INT32, "settles to int32, no tuple type"),
    (S.Missing(S.UNDECIDED), "settles to no type (undecided"),
    (TupleType((INT8, INT8)), "settles element 0 to int8, its own record to "
                              "int64"),
    (TupleType((STR, INT8)), "settles element 0 to str, its own record to "
                             "int64"),
    (TupleType((INT64,)), "the tuple of 2 at elements settles to "
                          "tuple[int64]"),
    (TupleType((INT64, INT8, INT8)), "the tuple of 2 at elements settles to "
                                     "tuple[int64, int8, int8]")])
def test_a_wrong_whole_tuple_record_fails(tmp_path, wrong, what) -> None:
    def retype(st) -> None:
        for src, recs in st.by_source.items():
            if isinstance(src, TpyTupleLiteral):
                st.by_source[src] = [(h, r, p, e._replace(type=wrong))
                                     for h, r, p, e in recs]
    assert _checked(_TUPLE, tmp_path) == []
    found = _checked(_TUPLE, tmp_path, retype)
    assert len(found) == 1 and what in found[0]


def test_a_whole_tuple_element_may_be_a_slot_offering_its_type(
        tmp_path) -> None:
    assert _checked("from typing import Any\n"
                    "from tpy import int8\n"
                    "def f(a: int8) -> None:\n"
                    "    t: tuple[int8 | str, int8 | None] = (23, 24)\n"
                    "    u: tuple[Any, int8] = (25, a)\n"
                    "    print(t, u)\n", tmp_path) == []


# A reader broken in one place, the records right.

_READ = ("from typing import cast\n"
         "from tpy import int8, int64\n"
         "def f(a: int8) -> None:\n"
         "    b: int64 = 2 + 3 + 6\n"
         "    c: int64 = 4 + 5\n"
         "    d: int8 = cast(int64, 7)\n"
         "    print(a, b, c, d)\n")


def _misread(monkeypatch, hits, answer) -> None:
    """`expr_type` answers `answer` for the expressions `hits` names."""
    right = S.expr_type
    monkeypatch.setattr(
        S, "expr_type", lambda module, e, parent_of, type_of:
        answer if hits(e) else right(module, e, parent_of, type_of))


@pytest.mark.parametrize("hits, answer, what", [
    (lambda e: getattr(e, "value", None) == 7, INT32,
     "7 reads as int32, its records settle to int8"),
    (lambda e: getattr(e, "value", None) == 4, INT32,
     "fold part 4 reads as int32, not as a part of its root"),
    (lambda e: getattr(e, "name", None) == "a", INT32,
     "the TpyName sema typed int8 reads as int32"),
    (lambda e: S.cast_of(e) is not None, INT64,
     "the TpyCall over a TpyIntLiteral reads as int64, the literal as int8")],
    ids=["literal", "fold part", "settled read", "cast"])
def test_a_wrong_reader_answer_fails(tmp_path, monkeypatch, hits, answer,
                                     what) -> None:
    assert _checked(_READ, tmp_path) == []
    _misread(monkeypatch, hits, answer)
    assert what in _checked(_READ, tmp_path)


def test_a_fold_root_that_is_not_above_its_part_fails(
        tmp_path, monkeypatch) -> None:
    right = S.folded_into

    def folded_into(module, e, parent_of):
        root = right(module, e, parent_of)
        if getattr(e, "value", None) == 4:
            return next(n for n in module.settled_types.by_source
                        if isinstance(n, TpyBinOp) and n is not root)
        return root
    monkeypatch.setattr(S, "folded_into", folded_into)
    assert _checked(_READ, tmp_path) == [
        "the root of fold part 4 is not above it"]


def test_a_fold_root_that_is_a_part_itself_fails(tmp_path, monkeypatch) -> None:
    def innermost(_module, e, parent_of):
        p = parent_of(e)
        return p if S.is_fold(p) else None
    monkeypatch.setattr(S, "folded_into", innermost)
    assert "the root of fold part 2 is a part itself" in _checked(
        _READ, tmp_path)


def test_a_wrong_fold_record_fails(tmp_path) -> None:
    source = ("from tpy import float32, int64\n"
              "def f() -> None:\n"
              "    y: int64 = 2 + 3\n"
              "    z: float32 = -2.5\n"
              "    print(y, z)\n")

    def retype(st) -> None:
        for src, recs in st.by_source.items():
            if isinstance(src, (TpyBinOp, TpyUnaryOp)):
                st.by_source[src] = [(h, r, p, e._replace(type=INT8))
                                     for h, r, p, e in recs]
    assert _checked(source, tmp_path, lower=True) == []
    assert sorted(_checked(source, tmp_path, retype, lower=True)) == [
        "TpyBinOp at TpyVarDecl.init [A] settles to int8, the lowering "
        "builds int64",
        "TpyUnaryOp at TpyVarDecl.init [A] settles to int8, the lowering "
        "builds float32"]


def test_swapped_boundaries_of_a_chained_middle_fail(tmp_path) -> None:
    source = ("from tpy import int8\n"
              "def f(a: int, k8: int8) -> bool:\n"
              "    return a < 6 < k8  # tpyc: settled(6: int & int8)\n")

    def swap(st) -> None:
        _retype(st, 6, lambda h, r, e: e._replace(
            type=INT8 if e.type == BIGINT else BIGINT))
    assert _checked(source, tmp_path) == []
    assert sorted(_checked(source, tmp_path, swap)) == [
        "6 compared with int settles to int8",
        "6 compared with int8 settles to int"]


@pytest.mark.parametrize("default, wrong, what", [
    ("int8 = 2 + 3", S.Missing("broken"),
     "TpyBinOp settles to no type (broken"),
    ("tuple[int8, int64] = (1, 2)", TupleType((INT8, INT8)),
     "settles element 1 to int8, its own record to int64")])
def test_a_wrong_default_record_fails(tmp_path, default, wrong, what) -> None:
    source = ("from tpy import int8, int64\n"
              f"def h(x: {default}) -> None:\n"
              "    print(x)\n"
              "h()\n")
    main = tmp_path / "main.py"
    main.write_text(source)
    _compiler, modules = _compile(source)
    entry = _entry(modules)
    entry.path = main
    assert settled_compare.check_module(entry, None) == []
    st = entry.ast.settled_types
    for copied in st.twins[entry.ast.functions[0].defaults[0]]:
        st.by_source[copied] = [(h, r, p, e._replace(type=wrong))
                                for h, r, p, e in st.by_source[copied]]
    found = [f.what for f in settled_compare.check_module(entry, None)]
    assert len(found) == 1 and what in found[0], found


def test_a_wrong_default_read_fails(tmp_path) -> None:
    """A default a landing answers by a read alone, and that read broken."""
    source = ("from tpy import int8, int64\n"
              "def h(x: tuple[int8, int64] = (1, 2)) -> None:\n"
              "    print(x)\n"
              "h()\n")
    main = tmp_path / "main.py"
    main.write_text(source)
    _compiler, modules = _compile(source)
    entry = _entry(modules)
    entry.path = main
    st = entry.ast.settled_types
    copied, = st.twins[entry.ast.functions[0].defaults[0]]
    del st.by_source[copied]
    assert settled_compare.check_module(entry, None) == []
    st.reads[copied] = entry.analyzer.ctx.expr_types[copied]
    assert [f.what for f in settled_compare.check_module(entry, None)] == [
        f"the read TpyTupleLiteral settles to {st.reads[copied]}, "
        f"still unsettled"]
    del st.reads[copied]
    found = [f.what for f in settled_compare.check_module(entry, None)]
    assert len(found) == 1 and found[0].startswith(
        "no settled type for the read TpyTupleLiteral"), found


def test_a_refused_gap_write_fails_outside_a_trial() -> None:
    lit = TpyIntLiteral(5)
    b = Boundary(lit, ("v", None))
    for depth, logged in ((0, 1), (1, 0)):
        ctx = SimpleNamespace(func=None, module_settled=IdentityMap(),
                              trial_depth=depth, at_query=False,
                              slot_step_commits=lambda: True)
        settled_compare._write(ctx, b, (), S.Settled(lit, INT64, "A",
                                                     S.Kind.CHECK),
                               standing=True)
        settled_compare._write(ctx, b, (), S.Settled(lit, INT8, "F",
                                                     S.Kind.GAP),
                               standing=False)
        assert len(vars(ctx).get(settled_compare._REFUSED, ())) == logged
        # The check's record stands either way.
        assert ctx.module_settled[lit][("v", None)][()].slot == INT64


def test_the_lowered_tables_are_walked_through_a_sealed_mapping() -> None:
    loc = SourceLocation(1, 0)
    lit = THIRLiteral(value=7, result_type=INT64, loc=loc)
    found, _parents, _ops = settled_compare_thir._literals(SimpleNamespace(
        table=MappingProxyType({"k": [lit]})))
    assert found == {(id(loc), 7): [lit]}
