"""The record of each comparison, membership test and loop
(`SemanticContext.operation`, `SemanticContext.loop`): which function runs,
decided once the body settled."""

import re

import pytest

from ..diagnostics import DiagnosticLevel, SemanticError
from ..modules.defs import BINOP_TO_METHOD
from ..parse import TpyBinOp, TpyIntLiteral, TpyNestedDef
from ..parse.nodes import walk_body_stmts
from ..thir.testutil import _compile, _entry
from ..type_def_registry import (float_traits_of, int_traits_of,
                                 is_big_int_type, is_bool_type)
from ..typesys import (BIGINT, BOOL, FLOAT, FLOAT32, INT8, INT16, INT32, INT64,
                       UINT8, UINT16, UINT32, UINT64, CompareHow, Comparison,
                       LoopHow, LoopSteps, is_float_type)
from .context import Operand, PendingOperation, loop_key
from .number_compare import comparison_type
from .operations import RECORDED_OPS

PRELUDE = """
from enum import Enum, IntEnum
from typing import (Any, Final, Iterable, Iterator, Literal, Protocol, Self,
                    TypedDict)
from tpy import (BytesView, Own, StrView, dispatch, int8, int16, int32, int64,
                 uint8, uint32, float32, char, String, readonly)
from tpy.extern import native


type Nest = int32 | tuple[int32, Nest | None]
type GenNest[T] = T | tuple[T, GenNest[T] | None]


class Plain(Enum):
    A = 1


class Level(IntEnum):
    LOW = 1


class Step(IntEnum):
    ONE = 1


@native("NativeBag")
class NativeBag:
    @native("has", args={"n": "compared"})
    @readonly
    def __contains__(self, n: int32) -> bool: ...


@native("NativeText")
class NativeText:
    @native("has", args={"n": "compared"})
    @readonly
    def __contains__(self, n: int32) -> bool: ...

    @native("each")
    @readonly
    def __iter__(self) -> Iterator[str]: ...


class E:
    def __init__(self, n: int32):
        self.n = n

    def __eq__(self, o: "E") -> bool:
        return self.n == o.n

    def __lt__(self, o: "E") -> bool:
        return self.n < o.n


def make() -> Own[list[E]]:
    return [E(1), E(2)]


def maybe() -> Own[E | None]:
    return E(1)


def take(e: Own[E]) -> int32:
    return e.n


class OnlyLess:
    def __init__(self, n: int32):
        self.n = n

    def __lt__(self, o: "OnlyLess") -> bool:
        return self.n < o.n


def either(n: int32) -> Own[E | OnlyLess]:
    if n > 0:
        return E(n)
    return OnlyLess(n)


class Sub(E):
    def __gt__(self, o: E) -> bool:
        return True


class Holds:
    e: E

    def __init__(self, n: int32):
        self.e = E(n)


class Lit:
    def __eq__(self, o: list[int16]) -> bool:
        return True

    def __lt__(self, o: dict[str, int16]) -> bool:
        return True

    def __contains__(self, o: list[int16]) -> bool:
        return True


class S(str):
    pass


class Loud(String):
    def __eq__(self, o: str) -> bool:
        return True


class Text(String):
    def __gt__(self, o: String) -> bool:
        return False


class Raw(bytes):
    pass


class Buf(bytearray):
    pass


class LoudBuf(bytearray):
    def __gt__(self, o: "LoudBuf") -> bool:
        return False


class Keys(TypedDict):
    name: str


class Cursor:
    def __iter__(self) -> "Cursor":
        return self

    def __next__(self) -> int32:
        raise StopIteration


class Both:
    def __iter__(self) -> Iterator[int32]:
        yield 7

    def __next__(self) -> str:
        raise StopIteration


class Fresh:
    def __iter__(self) -> Own["Fresh"]:
        return Fresh()

    def __next__(self) -> int32:
        raise StopIteration


class Wrap[T]:
    it: T

    def __init__(self, it: T):
        self.it = it

    def __iter__(self) -> T:
        return self.it


class Modes:
    @dispatch
    @readonly(False)
    def __contains__(self, n: int32) -> bool:
        return True

    @dispatch
    @readonly
    def __contains__(self, n: int32) -> bool:
        return False

    @dispatch
    @readonly(False)
    def __iter__(self) -> Iterator[int32]:
        yield 1

    @dispatch
    @readonly
    def __iter__(self) -> Iterator[int32]:
        yield 2


class SameName[T](set[T]):
    pass


class OtherName[E](set[E]):
    pass


class NoName(set[float32]):
    pass


class Swapped[A, B](dict[B, A]):
    pass


class Takes:
    def __iter__(self, n: int32) -> Iterator[int32]:
        yield n

    def __next__(self) -> int32:
        raise StopIteration


class Ticks:
    def __aiter__(self) -> "Ticks":
        return self

    async def __anext__(self) -> int32:
        raise StopAsyncIteration


"""


def _record(params: str, body: str, *, tparams: str = "",
            default_int: str = "int32", refused: str = "") -> Comparison:
    """The record of the one operation in `body`, a function's; `refused` is
    what refusing its two numbers says."""
    _, modules = _compile(
        PRELUDE + f"def probe{tparams}({params}) -> None:\n"
        + "".join(f"    {line}\n" for line in body.split("\n")),
        default_int=default_int)
    assert [d.message for d in _entry(modules).analyzer.diagnostics
            if d.level is DiagnosticLevel.ERROR and d.message.startswith(
                ("Cannot compare", "Cannot look for"))] == (
                    [refused] if refused else [])
    entry = _entry(modules)
    probe = next(f for f in entry.ast.functions if f.name == "probe")
    found = []

    def on_expr(e) -> None:
        if isinstance(e, TpyBinOp) and e.op in RECORDED_OPS:
            found.append(e)

    def on_stmt(st) -> None:
        if isinstance(st, TpyNestedDef):
            walk_body_stmts(st.func.body, on_expr, on_stmt)

    walk_body_stmts(probe.body, on_expr, on_stmt)
    (node,) = found
    return entry.analyzer.ctx.operation(node)


@pytest.mark.parametrize("params, expr, method, swapped, negated", [
    ("a: int32, b: int32", "a < b", "int32.__lt__", False, False),
    ("a: int, b: int32", "a > b", "int.__gt__", False, False),
    ("a: str, b: str", "a >= b", "str.__ge__", False, False),
    ("a: char", "a == 'x'", "char.__eq__", False, False),
    ("a: bool", "a is True", "bool.__eq__", False, False),
    ("a: E, b: E", "a < b", "E.__lt__", False, False),
    ("a: E, b: E", "a > b", "E.__lt__", True, False),
    ("a: E, b: E", "a != b", "E.__eq__", False, True),
    ("a: E, b: Sub", "a < b", "Sub.__gt__", True, False),
    ("a: str, b: S", "a < b", "S.__gt__", True, False),
    ("a: int32 | None, b: int32", "a < b", "int32.__lt__", False, False),
    ("a: list[int32], b: list[int32]", "a == b", "list.__eq__", False, False),
    ("a: float32", "a == 0.5", "float32.__eq__", False, False),
    # A container literal is ranked as the literal, as an argument, and has
    # its settled type as a receiver.
    ("a: Lit", "a == [1]", "Lit.__eq__", False, False),
    ("a: Lit", "[1] == a", "Lit.__eq__", True, False),
    ("a: Lit", "[1] in a", "Lit.__contains__", True, False),
    ("a: list[int32]", "a == [1, 2]", "list.__eq__", False, False),
    ("a: int32", "[1, 2] == [a, 2]", "Array.__eq__", False, False),
    ("a: dict[str, int32]", "'x' in a", "dict.__contains__", True, False),
    ("a: str, b: str", "a not in b", "str.__contains__", True, True),
    ("a: BytesView", "b'x' in a", "BytesView.__contains__", True, False),
])
def test_a_method_answers(params, expr, method, swapped, negated):
    record = _record(params, f"r = {expr}")
    assert record.how is CompareHow.METHOD
    assert record.call.method.name == method.split(".")[1]
    assert str(record.call.receiver_type).startswith(method.split(".")[0])
    assert (record.call.is_reverse, record.negated) == (swapped, negated)


@pytest.mark.parametrize("params, expr, how", [
    ("a: str, b: String", "a == b", CompareHow.TEXT),
    ("a: Literal['ab'], b: StrView", "a == b", CompareHow.TEXT),
    # Neither class's method is declared to take the other.
    ("a: Text, b: S", "a != b", CompareHow.TEXT),
    # Python asks the right class where the builtins differ too.
    ("a: Raw, b: LoudBuf", "a < b", CompareHow.NO_RULE),
    ("a: LoudBuf, b: Raw", "a > b", CompareHow.NO_RULE),
    ("a: LoudBuf, b: Raw", "a < b", CompareHow.TEXT),
    ("a: Raw, b: Buf", "a < b", CompareHow.TEXT),
    ("a: Buf, b: Raw", "a < b", CompareHow.TEXT),
    # `Loud.__eq__`, which Python runs, is declared to take no `Loud`
    # (BUGS.md#comparison-record-skips-refusing-method).
    ("a: Loud, b: Loud", "a == b", CompareHow.NO_RULE),
    ("a: Plain, b: Plain", "a is b", CompareHow.SAME_OBJECT),
    ("a: set[int32], b: set[int32]", "a < b", CompareHow.SUBSET),
    ("a: Keys", "'name' in a", CompareHow.FIELD),
    ("a: Any, b: Any", "a == b", CompareHow.BY_VALUE),
])
def test_no_one_method_answers(params, expr, how):
    record = _record(params, f"r = {expr}")
    assert (record.how, record.call) == (how, None)


def _runs(record: Comparison) -> str:
    """The method `record` runs with its parameter, "" where none does."""
    if record.how is not CompareHow.METHOD:
        return ""
    (param,) = record.call.method.params
    return f"{record.call.receiver_type}.{record.call.method.name}({param.type})"


_SWAPPED = {"==": "==", "!=": "!=", "<": ">", ">": "<", "<=": ">=",
            ">=": "<="}


@pytest.mark.parametrize("params, left, op, right, both", [
    ("a: int32, b: int64", "a", "<", "b", "int64"),
    ("a: bool, b: int32", "a", "==", "b", "int32"),
    ("a: int64, b: uint32", "a", ">=", "b", "int64"),
    ("a: int32, b: float", "a", "<", "b", "float"),
    ("a: float32, b: float", "a", "==", "b", "float"),
    ("a: uint32, b: int", "a", "<=", "b", "int"),
    ("a: Level, b: int32", "a", "<", "b", "int32"),
    ("a: Level, b: Level", "a", "==", "b", "int32"),
    ("a: Level, b: Step", "a", "==", "b", "int32"),
    ("a: Level, b: float", "a", "<", "b", "float"),
    ("a: readonly[int32], b: readonly[int64]", "a", "<", "b", "int64"),
    ("a: float", "1", "<", "a", "float"),
    ("a: uint8", "a", "<", "300", "int32"),
    ("a: uint8", "a", "<", "200", "uint8"),
    ("a: uint32", "a", ">", "-3000000000", "int64"),
    ("a: uint32", "a", "==", "(c := 2)", "uint32"),
    ("a: float32", "a", "<", "0.1", "float"),
    ("a: float32", "a", "==", "0.1", "float"),
    ("a: float32", "a", "<", "0.5", "float32"),
])
@pytest.mark.parametrize("default_int", ["int32", "BigInt"])
def test_two_numbers_compare_in_one_type(params, left, op, right, both,
                                         default_int):
    for a, how, b in (left, op, right), (right, _SWAPPED[op], left):
        record = _record(params, f"r = {a} {how} {b}",
                         default_int=default_int)
        name = "__eq__" if how == "!=" else BINOP_TO_METHOD[how]
        assert _runs(record) == f"{both}.{name}({both})"
        assert not record.call.is_reverse


@pytest.mark.parametrize("params, expr, method", [
    ("n: int64, xs: list[int32]", "n in xs", "list[int32].__contains__(int64)"),
    ("n: int64, s: set[int32]", "n in s", "set[int32].__contains__(int64)"),
    ("i: int32, s: set[int64]", "i in s", "set[int64].__contains__(int64)"),
    ("n: int64, d: dict[str, int32]", "n in d.values()",
     "dict_values[str, int32].__contains__(int64)"),
    ("n: int64, d: dict[str, int32 | None]", "n in d.values()",
     "dict_values[str, int32 | None].__contains__(int64)"),
    ("s: set[float32]", "0.1 in s", "set[float32].__contains__(float32)"),
    ("s: set[float32]", "16777217 in s", "set[float32].__contains__(float32)"),
    # A subclass looks up what the set or dict it extends does, whatever its
    # own type parameters are called.
    ("s: SameName[float32]", "16777217 in s",
     "SameName[float32].__contains__(float32)"),
    ("s: OtherName[float32]", "16777217 in s",
     "OtherName[float32].__contains__(float32)"),
    ("s: NoName", "16777217 in s", "NoName.__contains__(float32)"),
    ("s: Swapped[int32, float32]", "16777217 in s",
     "Swapped[int32, float32].__contains__(float32)"),
    ("n: int64, s: OtherName[int32]", "n in s",
     "OtherName[int32].__contains__(int64)"),
    ("ys: list[float32]", "0.1 in ys", "list[float32].__contains__(float)"),
    ("d: dict[str, float32]", "0.1 in d.values()",
     "dict_values[str, float32].__contains__(float)"),
    ("u: uint32", "u in {1, 2}", "set[int32].__contains__(uint32)"),
    ("u: uint32", "u in [1, 2]", "Array[int32, 2].__contains__(uint32)"),
    # A class with no iteration, and one whose elements are no numbers: an
    # ordinary call, at the parameter it declares.
    ("n: int8, b: NativeBag", "n in b", "NativeBag.__contains__(int32)"),
    ("n: int8, b: NativeText", "n in b", "NativeText.__contains__(int32)"),
])
def test_a_needle_enters_at_the_type_the_lookup_compares_in(
        params, expr, method):
    assert _runs(_record(params, f"r = {expr}")) == method


_NEITHER = "neither type has every value of the other"


@pytest.mark.parametrize("params, expr, refused", [
    ("a: int64, b: float", "a == b",
     f"Cannot compare int64 with float: {_NEITHER}. Write float(...) around "
     "the int64 (exact only up to 2**53)"),
    ("a: int32, b: uint32", "a < b",
     f"Cannot compare int32 with uint32: {_NEITHER}. Write int64(...) around "
     "one of them"),
    ("a: float", "a == 9007199254740993",
     "Cannot compare float with the constant 9007199254740993: float has no "
     "such value"),
    ("a: float32", "a == 16777217",
     "Cannot compare float32 with the constant 16777217: float32 has no such "
     "value. Write float(...) around the float32"),
    ("a: float", "9007199254740992.0 < 9007199254740993",
     "Cannot compare the constant 9007199254740992.0 with the constant "
     "9007199254740993: no number type has both"),
])
def test_two_numbers_no_one_type_holds_are_refused(params, expr, refused):
    record = _record(params, f"r = {expr}", refused=refused)
    assert (record.how, record.call) == (CompareHow.NUMBERS, None)


@pytest.mark.parametrize("params, expr, said", [
    ("e: Level, o: float | None", "e == o",
     "Cannot compare 'Level' with 'float'"),
    ("e: Level, o: bool | None", "e == o",
     "Cannot compare 'Level' with 'bool'"),
    # C++ would wrap it to -1.
    ("n: int64", "n in (18446744073709551615, 7)",
     "Tuple element type 'int' is not compatible with membership test type "
     "'int64'"),
    ("n: int64", "18446744073709551615 in (n, 3)",
     "Tuple element type 'int64' is not compatible with membership test type "
     "'int'"),
    ("u: uint32, i: int32", "(u, (i, 1)) == ((1, 1),)",
     "Cannot compare tuples of different lengths: "
     "tuple[uint32, tuple[int32, int32]] vs tuple[tuple[int32, int32]]"),
    ("a: uint8", "(a, 1) in ((300, 1), (44, 2))",
     "Tuple element type 'tuple[int32, int32]' is not compatible with "
     "membership test type 'tuple[uint8, int32]'"),
])
def test_the_type_check_refuses_first(params, expr, said):
    with pytest.raises(SemanticError, match=re.escape(said)):
        _record(params, f"r = {expr}")


def _extremes(t) -> list[int]:
    """Values of number type `t` a narrower or a differently signed type, or
    a float of fewer digits, does not have."""
    if is_bool_type(t):
        return [0, 1]
    if is_float_type(t):
        return [int(float_traits_of(t).max_finite)]
    if is_big_int_type(t):
        return [-(10 ** 400), 10 ** 400]
    traits = int_traits_of(t)
    return [traits.min_value, traits.max_value]


def _has(t, value: int) -> bool:
    if is_float_type(t):
        return float_traits_of(t).rounded(value) == value
    if is_big_int_type(t):
        return True
    low, high = _extremes(t)
    return low <= value <= high


_NUMBERS = (BOOL, INT8, INT16, INT32, INT64, UINT8, UINT16, UINT32, UINT64,
            BIGINT, FLOAT32, FLOAT)


def test_the_comparison_type_has_the_values_of_both():
    for a in _NUMBERS:
        for b in _NUMBERS:
            both = comparison_type(a, b)
            assert both == comparison_type(b, a)
            fits = [t for t, other in ((a, b), (b, a))
                    if all(_has(t, v) for v in _extremes(other))
                    and not (is_float_type(other) and not is_float_type(t))]
            assert (both in fits) if fits else both is None


def _picks(record: Comparison | None) -> tuple[str, bool, bool] | None:
    return record and (
        f"{record.call.receiver_type}.{record.call.method.name}",
        record.call.is_reverse, record.negated)


BOTH_LT = ("Sub.__gt__", True, False), ("E.__lt__", False, False)


@pytest.mark.parametrize("params, body, first, left_first", [
    ("a: E, b: Sub", "r = a < b", *BOTH_LT),
    ("a: E, b: readonly[Sub]", "r = a < b", *BOTH_LT),
    ("a: E, b: Sub", "r = a != b",
     ("Sub.__eq__", True, True), ("E.__eq__", False, True)),
    ("a: str, b: S", "r = a <= b",
     ("S.__ge__", True, False), ("str.__le__", False, False)),
    # A view and a String are a `str` in Python; the method is the one of
    # the operand's own type.
    ("a: String, b: S", "r = a <= b",
     ("S.__ge__", True, False), ("String.__le__", False, False)),
    ("a: str, b: S", "t = a\nr = t <= b",
     ("S.__ge__", True, False), ("StrView.__le__", False, False)),
    ("a: BytesView, b: Raw", "r = a <= b",
     ("Raw.__ge__", True, False), ("BytesView.__le__", False, False)),
    # So is a class derived from String.
    ("a: String, b: Text", "r = a < b",
     ("Text.__gt__", True, False), ("String.__lt__", False, False)),
    ("a: str, b: Text", "r = a < b",
     ("Text.__gt__", True, False), ("str.__lt__", False, False)),
    ("a: StrView, b: Text", "r = a < b",
     ("Text.__gt__", True, False), ("StrView.__lt__", False, False)),
    ("a: E, b: Sub | None", "if b:\n    r = a < b", *BOTH_LT),
    ("b: Sub", "r = maybe() == b",
     ("Sub.__eq__", True, False), ("E.__eq__", False, False)),
    ("h: Holds, b: Sub", "r = h.e < b", *BOTH_LT),
    # Whatever the left operand is: a new object, one of two, one a local
    # holds.
    ("b: Sub", "r = E(1) < b", *BOTH_LT),
    ("b: Sub", "a: E = Sub(1)\nr = a < b", *BOTH_LT),
    ("a: E, b: Sub, t: bool", "r = (E(1) if t else a) < b", *BOTH_LT),
    ("b: Sub", "r = (a := E(1)) < b", *BOTH_LT),
    # No strict subclass on the right.
    ("a: Sub, b: E", "r = a < b", ("Sub.__lt__", False, False), None),
    ("a: Text, b: Text", "r = a < b", ("Text.__lt__", False, False), None),
])
def test_a_right_operand_of_a_subclass_is_asked_first(
        params, body, first, left_first):
    record = _record(params, body)
    if record.how is CompareHow.OPTIONAL:
        (record,) = record.parts
    assert _picks(record) == first
    assert _picks(record.left_first) == left_first


def test_each_pair_of_a_union_lists_both_methods():
    record = _record("b: Sub", "r = either(1) != b")
    (pair, _) = record.parts
    assert (_picks(pair), _picks(pair.left_first)) == (
        ("Sub.__eq__", True, True), ("E.__eq__", False, True))


def test_a_plain_enum_has_no_order():
    record = _record("a: Plain | int32, b: Plain | int32", "r = a < b")
    assert _hows(record.parts) == [CompareHow.NO_RULE] * 3 + [
        CompareHow.METHOD]
    record = _record("a: Plain | int32, b: Plain | int32", "r = a == b")
    assert record.parts[0].how is CompareHow.SAME_OBJECT


def test_a_class_constant_has_its_record():
    _, modules = _compile(
        PRELUDE + "class Limits:\n    ABOVE: Final[bool] = 3 > 2\n")
    ctx = _entry(modules).analyzer.ctx
    assert [n.op for n, r in ctx.operations.items()
            if isinstance(r, Comparison)
            and n.loc.line > PRELUDE.count("\n")] == [">"]


def test_a_readonly_operand_picks_the_readonly_variant():
    for params, readonly in ("a: Modes", False), ("a: readonly[Modes]", True):
        record = _record(params, "r = 1 in a")
        assert record.call.method.declared_readonly is readonly
        (steps,) = _loops(params, "for v in a:\n    pass")
        assert steps.iter_fi.declared_readonly is readonly


def test_an_open_type_compares_by_value():
    record = _record("a: T, b: T", "r = a == b", tparams="[T]")
    assert record.how is CompareHow.BY_VALUE


def _hows(records) -> list[CompareHow]:
    return [r.how for r in records]


def test_a_tuple_has_a_part_per_element():
    record = _record("a: tuple[int32, str], b: tuple[uint32, str]",
                     "r = a != b", refused=(
        "Cannot compare int32 with uint32 in element 0 of the tuples: "
        "neither type has every value of the other"))
    assert record.how is CompareHow.ELEMENTS and record.negated
    assert _hows(record.parts) == [CompareHow.NUMBERS, CompareHow.METHOD]
    record = _record("i: int32, x: float, n: int64", "r = (i, x) < (n, i)")
    assert list(map(_runs, record.parts)) == [
        "int64.__eq__(int64)", "float.__eq__(float)"]
    assert list(map(_runs, record.order_parts)) == [
        "int64.__lt__(int64)", "float.__lt__(float)"]
    ordered = _record("a: tuple[int32, E], b: tuple[int32, E]", "r = a < b")
    assert [p.call.method.name for p in ordered.parts] == ["__eq__"] * 2
    assert [p.call.method.name for p in ordered.order_parts] == ["__lt__"] * 2
    # An element without `__eq__` is ordered both ways, never by address.
    record = _record("a: tuple[OnlyLess, int32], b: tuple[OnlyLess, int32]",
                     "r = a < b")
    assert record.parts == () and len(record.order_parts) == 2


def test_an_optional_and_a_union_have_parts():
    record = _record("a: int32 | None, b: int64", "r = a == b")
    assert record.how is CompareHow.OPTIONAL
    assert list(map(_runs, record.parts)) == ["int64.__eq__(int64)"]
    record = _record("a: int32 | str, b: int32 | str", "r = a == b")
    assert record.how is CompareHow.UNION and len(record.parts) == 4


@pytest.mark.parametrize("params, negated, parts", [
    ("a: tuple[Plain], b: tuple[Plain]", True, [False]),
    ("a: Plain | None, b: Plain", False, [True]),
    ("a: E | int32, b: E", False, [True, True]),
])
def test_not_equal_negates_a_tuple_and_the_parts_of_the_others(
        params, negated, parts):
    record = _record(params, "r = a != b")
    assert record.negated is negated
    assert [p.negated for p in record.parts] == parts


@pytest.mark.parametrize("params", [
    "a: Nest, b: Nest", "a: GenNest[int32], b: GenNest[int32]"])
def test_a_recursive_alias_has_no_parts_inside_itself(params):
    record = _record(params, "r = a == b")
    assert record.how is CompareHow.UNION
    (nested,) = [p for p in record.parts if p.how is CompareHow.ELEMENTS]
    (inner,) = nested.parts[1].parts
    assert (inner.how, inner.parts) == (CompareHow.UNION, ())


def test_membership_by_iteration_compares_the_element_with_the_needle():
    record = _record("n: int32", "r = n in range(5)")
    assert record.how is CompareHow.ITERATE
    assert _hows(record.parts) == [CompareHow.METHOD]
    record = _record("n: int32", "r = n not in (1, 2)")
    assert record.how is CompareHow.ELEMENTS and record.negated
    assert len(record.parts) == 2


def test_the_type_is_the_settled_one():
    """An unmutated list literal is an Array only once the body ended."""
    record = _record("n: int32", "xs = [1, 2]\nr = n in xs")
    assert str(record.call.receiver_type).startswith("Array")


@pytest.mark.parametrize("bound, grown, op, receiver", [
    ("[1, 2]", "", "n in x", "Array"),
    ("[1, 2]", "x.append(3)", "n in x", "list"),
    ("'ab'", "", "x == t", None),
    ("'ab'", "x += t", "x == t", "str"),
])
def test_a_captured_local_has_the_type_its_function_settles(
        bound, grown, op, receiver):
    """The nested def ends before the enclosing body decides the type: an
    unmutated string stays a view, which no `str` method compares."""
    record = _record("n: int32, t: str", "\n".join(filter(None, (
        f"x = {bound}", grown,
        "def inner(n: int32, t: str) -> bool:", f"    return {op}"))))
    if receiver is None:
        assert record.how is CompareHow.TEXT
    else:
        assert str(record.call.receiver_type).startswith(receiver)


def _loops(params: str, body: str, *, tparams: str = "",
           is_async: bool = False) -> list[LoopSteps]:
    """The records of the loops in `body`, a function's, in the order they
    were written."""
    _, modules = _compile(
        PRELUDE + "async " * is_async
        + f"def probe{tparams}({params}) -> None:\n"
        + "".join(f"    {line}\n" for line in body.split("\n")))
    ctx = _entry(modules).analyzer.ctx
    in_probe = PRELUDE.count("\n") + 1
    return [r for n, r in ctx.operations.items() if isinstance(r, LoopSteps)
            and n.iterable.loc.line > in_probe]


@pytest.mark.parametrize("params, source, how, iter_ret, own_next", [
    ("a: Cursor", "a", LoopHow.STEP_SOURCE, "Ref[Cursor]", True),
    ("a: Both", "a", LoopHow.CALL_ITER, "Iterator[int32]", False),
    ("a: Fresh", "a", LoopHow.CALL_ITER, "Own[Fresh]", False),
    ("a: Takes", "a", LoopHow.STEP_SOURCE, None, True),
    ("a: Fresh | None", "a", LoopHow.CALL_ITER, "Own[Fresh]", False),
    ("a: list[int32]", "a", LoopHow.CALL_ITER, "Iterator[T]", False),
    ("a: Iterable[int32]", "a", LoopHow.BY_VALUE, None, False),
    ("a: int32", "range(a)", LoopHow.INTRINSIC, None, False),
])
@pytest.mark.parametrize("form", ["for v in {}:\n        pass",
                                  "r = [v for v in {}]"])
def test_a_loop_names_what_it_steps(params, source, how, iter_ret, own_next,
                                    form):
    (steps,) = _loops(params, "if a is not None:\n    " + form.format(source)
                      if "None" in params else form.format(source).replace(
                          "        ", "    "))
    assert steps.how is how
    assert (steps.iter_fi and str(steps.iter_fi.return_type)) == iter_ret
    assert (steps.steps_by_own_next, steps.consumes) == (own_next, False)


def test_a_loop_steps_what_the_type_parameter_is_here():
    (steps,) = _loops("a: Wrap[Cursor]", "for v in a:\n    pass")
    assert steps.how is LoopHow.CALL_ITER
    assert steps.next_fi is not None
    assert steps.next_fi.owning_type_qname.endswith("Cursor")


def test_an_enum_class_runs_no_method():
    (steps,) = _loops("a: Level", "for v in Level:\n    pass")
    assert steps == LoopSteps(LoopHow.INTRINSIC)


def test_an_async_loop_reads_the_async_methods():
    (steps,) = _loops("a: Ticks", "async for v in a:\n    pass",
                      is_async=True)
    assert steps.how is LoopHow.STEP_SOURCE
    assert steps.iter_fi.name == "__aiter__"
    assert steps.next_fi.name == "__anext__"


def test_a_generator_expression_loop_is_its_clause():
    """At the type its source has where it is written, though its frame
    takes the source as an iterable."""
    _, modules = _compile(
        PRELUDE + "def probe(b: list[Both]) -> None:\n"
        "    print(sum(e.n + w for e in make() for x in b for w in x))\n")
    entry = _entry(modules)
    (frame,) = [f for f in entry.ast.functions if f.is_genexpr]
    ctx = entry.analyzer.ctx
    loops = frame.genexpr_loops
    assert len(loops) == 3
    assert all(loop_key(n) is n.comp_clause for n in loops)
    assert [str(ctx.loop(n).iter_fi.return_type) for n in loops] == [
        "Iterator[T]", "Iterator[T]", "Iterator[int32]"]


@pytest.mark.parametrize("tail, consumes", [("", True),
                                            ("\nprint(len(xs))", False)])
def test_a_loop_that_takes_its_source_over_says_so(tail, consumes):
    (steps,) = _loops("n: int32", "xs = [E(1), E(2)]\nout: list[E] = []\n"
                      "xs.append(E(n))\nfor x in xs:\n    out.append(x)" + tail)
    assert steps.consumes is consumes
    assert steps.iter_fi.is_consuming is consumes


def test_a_loop_turned_back_to_borrowing_does_not_take_over():
    """`xs` is another function's list on the second pass, which only the
    settle knows."""
    steps = _loops("ps: list[E]", "xs = make()\nfor i in range(2):\n"
                   "    for x in xs:\n        take(x)\n    xs = ps")
    assert [s.how for s in steps].count(LoopHow.INTRINSIC) == 1
    (over_xs,) = [s for s in steps if s.how is LoopHow.CALL_ITER]
    assert not over_xs.consumes and not over_xs.iter_fi.is_consuming


def test_membership_by_iteration_says_how_it_steps():
    record = _record("a: Both", "r = 7 in a")
    assert record.how is CompareHow.ITERATE
    assert record.steps.how is LoopHow.CALL_ITER


def test_a_query_of_a_default_leaves_nothing_and_its_analysis_a_record():
    """No default a program may write holds a comparison today, so the
    judge's two analyses of one run on a node of the test's own."""
    _, modules = _compile("def probe(a: int) -> None:\n    print(a)\n")
    analyzer = _entry(modules).analyzer
    ctx, judge = analyzer.ctx, analyzer.registrar.judge
    node = TpyBinOp(TpyIntLiteral(1), "<", TpyIntLiteral(2))
    pending = list(ctx.func.pending_operations)
    # As `DefaultJudge.check_at` asks.
    with ctx.trial_scope(), judge._slot_analysis(query=True):
        analyzer.expr.analyze_expr(node)
        assert [op.node for op in ctx.func.pending_operations] == [node]
    assert ctx.func.pending_operations == pending
    assert ctx.operations.get(node) is None
    with judge._slot_analysis():
        analyzer.expr.analyze_expr(node)
    assert ctx.func.pending_operations == pending
    assert ctx.operation(node).how is CompareHow.METHOD


def test_a_trial_leaves_no_record_and_a_settled_body_takes_none():
    _, modules = _compile("def probe(a: int, b: int) -> None:\n    r = a < b\n")
    ctx = _entry(modules).analyzer.ctx
    (node,) = [e for e in ctx.operations if isinstance(e, TpyBinOp)]
    op = PendingOperation(TpyBinOp(node.left, "<", node.right),
                          Operand(ctx.get_expr_type(node.left)),
                          Operand(ctx.get_expr_type(node.right)))
    ctx.reset_function_tracking()
    with ctx.trial_scope():
        ctx.register_operation(op)
        ctx.write_operation_records()
        assert ctx.operation(op.node).how is CompareHow.METHOD
        ctx.register_operation(op)
    assert ctx.func.pending_operations == []
    with pytest.raises(AssertionError, match="without a record"):
        ctx.operation(op.node)
    ctx.func.settled = True
    with pytest.raises(AssertionError, match="after its body settled"):
        ctx.register_operation(op)
