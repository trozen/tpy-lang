"""A readonly receiver runs a method only when the method is declared
readonly: the refusals and their remedies, read off the declaration."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from ..diagnostics import SemanticError
from ..thir.testutil import _compile
from ..typesys import FunctionInfo, INT32
from .receiver_calls import readonly_receiver_refusal


def test_protocol_self_readonly_refused_through_an_alias() -> None:
    # The annotation is resolved, not matched by its spelling.
    with pytest.raises(SemanticError,
                       match=r"'self: readonly\[Self\]' is not supported on "
                             r"protocol methods yet \('tick' of 'Counter'\)"):
        _compile("""
from typing import Protocol, Self
from tpy import int32, readonly as ro
class Counter(Protocol):
    def tick(self: ro[Self]) -> int32: ...
""")


def test_protocol_self_readonly_refused_quoted() -> None:
    with pytest.raises(SemanticError,
                       match=r"'self: readonly\[Self\]' is not supported on "
                             r"protocol methods yet"):
        _compile("""
from typing import Protocol, Self
from tpy import int32, readonly
class Counter(Protocol):
    def tick(self: "readonly[Self]") -> int32: ...
""")


def test_protocol_self_readonly_refused_by_the_protocol_name() -> None:
    with pytest.raises(SemanticError,
                       match=r"'self: readonly\[Self\]' is not supported on "
                             r"protocol methods yet \('read' of 'Reader'\)"):
        _compile("""
from __future__ import annotations
from typing import Protocol
from tpy import int32, readonly
class Reader(Protocol):
    def read(self: readonly[Reader]) -> int32: ...
""")


def test_declared_callee_that_lends_a_handle_is_named_so() -> None:
    # A declared-readonly callee refused for the writable handle it lends.
    fi = FunctionInfo(name="get", params=[], return_type=INT32,
                      declared_readonly=True, owning_type_qname="m.Box")
    ctx = SimpleNamespace(func=None)
    assert readonly_receiver_refusal(ctx, fi, "get", None) == (
        "Cannot call non-readonly method 'get' on readonly reference: "
        "'Box.get' hands out a writable reference into its receiver")


def test_condvar_waits_on_a_readonly_guard() -> None:
    # `Condvar.wait` declares its guard parameter readonly.
    _compile("""
from tpy import int32, readonly
from tpy.sync import Condvar, MutexGuard
def waiter(cv: Condvar, guard: readonly[MutexGuard[int32]]) -> None:
    cv.wait(guard)
print(1)
""")


def test_with_exit_declared_mutable_is_refused() -> None:
    # A declared `__enter__` does not cover a `@readonly(False)` `__exit__`.
    with pytest.raises(SemanticError,
                       match=r"'Guard.__exit__' is declared @readonly\(False\), "
                             r"so it does not run on a readonly receiver"):
        _compile("""
from tpy import int32, readonly
class Guard:
    def __init__(self) -> None:
        pass
    @readonly
    def __enter__(self) -> int32:
        return 5
    @readonly(False)
    def __exit__(self, exc_type, exc_value, traceback) -> None:
        pass
def use(g: readonly[Guard]) -> None:
    with g as v:
        print(v)
use(Guard())
""")


_READONLY_LIST = r"Cannot pass readonly\[list\[int32\]\]"


@pytest.mark.parametrize("param,arg,refusal", [
    ("out: Span[int32]", "x", _READONLY_LIST),
    ("*outs: list[int32]", "x", _READONLY_LIST),
    ("out: tuple[list[int32], int32]", "(x, 1)", _READONLY_LIST),
    ("out: Ptr[Cell]", "c", r"Cannot take mutable pointer to read-only"),
])
def test_receiver_only_method_keeps_writable_parameters(param: str, arg: str,
                                                         refusal: str) -> None:
    # A mutable Span, a pack of references, a tuple holding one, a mutable
    # Ptr: each lets the callee write, so `self: readonly[Self]` does not
    # cover it.
    with pytest.raises(SemanticError, match=refusal):
        _compile(f"""
from typing import Self
from tpy import Ptr, Span, int32, readonly
class Cell:
    n: int32
    def __init__(self) -> None:
        self.n = 1
class Writer:
    def __init__(self) -> None:
        pass
    def change(self: readonly[Self], {param}) -> None:
        pass
def use(s: readonly[Writer], x: readonly[list[int32]],
        c: readonly[Cell]) -> None:
    s.change({arg})
cell = Cell()
use(Writer(), [2], cell)
""")


def test_overload_stub_self_annotation_is_validated() -> None:
    # A stub's `self` is held to a lone method's rules, not dropped.
    with pytest.raises(SemanticError,
                       match=r"is allowed as a type annotation for 'self', "
                             r"got 'readonly\[Counter\]'"):
        _compile("""
from typing import overload
from tpy import int32, readonly
class Counter:
    n: int32
    def __init__(self) -> None:
        self.n = 0
    @overload
    def step(self: readonly[Counter], arg: int32) -> int32: ...
    @overload
    def step(self, arg: str) -> int32: ...
    def step(self, arg: int32 | str) -> int32:
        self.n += 1
        return self.n
print(Counter().step(1))
""")


def test_auto_readonly_member_told_to_declare_its_parameters() -> None:
    # `@readonly` does not combine with `self: auto_readonly[Self]`: the
    # remedy is the parameter access.
    with pytest.raises(SemanticError,
                       match=r"'Adapter.inspect' takes only its receiver "
                             r"readonly, .* -- declare its parameters "
                             r"readonly$"):
        _compile("""
from typing import Protocol, Self
from tpy import auto_readonly, int32, readonly
class Reader(Protocol):
    @readonly
    def inspect(self, xs: list[int32]) -> int32: ...
class Adapter:
    def __init__(self) -> None:
        pass
    def inspect(self: auto_readonly[Self], xs: list[int32]) -> int32:
        return len(xs)
def use(t: Reader) -> int32:
    return 1
print(use(Adapter()))
""")


def test_pure_auto_readonly_self_meets_readonly_requirement() -> None:
    # `@pure` protects every operand whatever `self` spells, so the
    # conformance the receiver-only form misses holds (the `Reader` variant
    # of a dispatch pair matches by it too).
    _compile("""
from typing import Protocol, Self
from tpy import auto_readonly, int32, pure, readonly
class Reader(Protocol):
    @readonly
    def inspect(self, xs: list[int32]) -> int32: ...
class Adapter:
    def __init__(self) -> None:
        pass
    @pure
    def inspect(self: auto_readonly[Self], xs: list[int32]) -> int32:
        return len(xs)
def use(t: Reader) -> int32:
    return 1
print(use(Adapter()))
""")


def test_pure_auto_readonly_self_generic_method_compiles() -> None:
    # No pair beside `@pure`, so no generic-method pair refusal.
    _compile("""
from typing import Self
from tpy import auto_readonly, int32, pure
class Adapter:
    @pure
    def identity[T](self: auto_readonly[Self], x: T) -> T:
        return x
print(Adapter().identity(int32(3)))
""")


def test_temporary_bag_is_not_offered_the_cursor_remedy() -> None:
    # A temporary owner's element cannot outlive the call either way.
    with pytest.raises(SemanticError,
                       match=r"cannot copy non-copyable type 'Cell' into the "
                             r"result of 'max\(\.\.\.\)' \(use Own"):
        _compile("""
from tpy import Span, SpanIter, int32, nocopy, readonly
@nocopy
class Cell:
    n: int32
    def __init__(self, n: int32) -> None:
        self.n = n
class PlainBag:
    xs: list[Cell]
    def __init__(self) -> None:
        self.xs = [Cell(3), Cell(7)]
    @readonly
    def __span__(self) -> Span[readonly[Cell]]:
        return self.xs
    def __iter__(self) -> SpanIter[readonly[Cell]]:
        return SpanIter(self.__span__())
def key(x: readonly[Cell]) -> int32:
    return x.n
def run() -> None:
    winner = max(PlainBag(), key=key)
    print(winner.n)
run()
""")


_RECEIVER_ONLY = """
from typing import Protocol, Self
from tpy import Ptr, auto_readonly, int32, readonly
class Cell:
    n: int32
    def __init__(self) -> None:
        self.n = 1
class Box:
    n: int32
    def __init__(self) -> None:
        self.n = 2
class Reader(Protocol):
    @readonly
    def inspect(self, {param}) -> int32: ...
class Adapter:
    def __init__(self) -> None:
        pass
    def inspect(self: {receiver}, {param}) -> int32:
        return 1
def use[T: Reader](r: T) -> int32:
    return 7
print(use(Adapter()))
"""

_RECEIVER_FORMS = ["readonly[Self]", "auto_readonly[Self]"]


@pytest.mark.parametrize("receiver", _RECEIVER_FORMS)
@pytest.mark.parametrize("param", [
    # Each already is what `@readonly` makes it: readonly protects nothing.
    "o: dict_keys[int32, int32]",
    "o: tuple[Ptr[readonly[Cell]], int32]",
    # Each reference arm spelled readonly.
    "o: readonly[Cell] | None",
    "o: readonly[Cell] | readonly[Box]",
])
def test_receiver_only_member_meets_readonly_requirement(receiver: str,
                                                         param: str) -> None:
    _compile(_RECEIVER_ONLY.format(receiver=receiver, param=param))


@pytest.mark.parametrize("receiver", _RECEIVER_FORMS)
def test_receiver_only_member_with_plain_tuple_element_misses(
        receiver: str) -> None:
    # A plain reference element of a tuple parameter stays writable.
    with pytest.raises(SemanticError,
                       match=r"^Type Adapter does not conform to protocol "
                             r"Reader in argument 'r'"):
        # A protocol parameter words the conformance (a bound would not).
        _compile(_RECEIVER_ONLY.format(
            receiver=receiver, param="o: tuple[int32, Box]").replace(
                "def use[T: Reader](r: T)", "def use(r: Reader)"))


def test_indexed_bag_is_offered_the_cursor_remedy() -> None:
    # An element of a list outlives the call, so declaring `__iter__` lends.
    with pytest.raises(SemanticError,
                       match=r"-- if iterating writes nothing of the receiver, "
                             r"declare 'PlainBag.__iter__' @readonly to "
                             r"lend the element"):
        _compile("""
from tpy import Span, SpanIter, int32, nocopy, readonly
@nocopy
class Cell:
    n: int32
    def __init__(self, n: int32) -> None:
        self.n = n
class PlainBag:
    xs: list[Cell]
    def __init__(self) -> None:
        self.xs = [Cell(3), Cell(7)]
    @readonly
    def __span__(self) -> Span[readonly[Cell]]:
        return self.xs
    def __iter__(self) -> SpanIter[readonly[Cell]]:
        return SpanIter(self.__span__())
def key(x: readonly[Cell]) -> int32:
    return x.n
def run() -> None:
    bags = [PlainBag()]
    winner = max(bags[0], key=key)
    print(winner.n)
run()
""")



_READER = """
from typing import Protocol
from tpy import Fn, dispatch, int32, readonly
class Reader(Protocol):
    @readonly
    def read(self) -> int32: ...
class Gauge:
    def read(self) -> int32: return 7
"""

_PLAIN_READ = (r": 'Gauge' fills the @readonly 'read' of 'Reader' with a "
               r"plain method$")


@pytest.mark.parametrize("body, head", [
    # Membership over an overloaded __contains__.
    ("""
class Bag:
    @dispatch
    def __contains__(self, x: Reader) -> bool: return True
    @dispatch
    def __contains__(self, x: str) -> bool: return False
def run(b: Bag, g: Gauge) -> None:
    print(g in b)
""", r"Type mismatch in membership test: expected Reader or str, got Gauge"),
    # A binary operator's forward dunder.
    ("""
class Left:
    def __add__(self, other: Reader) -> int32: return 1
def run(a: Left, g: Gauge) -> None:
    print(a + g)
""", r"Invalid operand types for '\+': Left and Gauge"),
    # Its reflected dunder, a later step of the same resolution.
    ("""
class Right:
    def __radd__(self, other: Reader) -> int32: return 1
def run(a: Right, g: Gauge) -> None:
    print(g + a)
""", r"Invalid operand types for '\+': Gauge and Right"),
    # A subscript names the member as its explicit __getitem__ call does.
    ("""
class Pick:
    @dispatch
    def __getitem__(self, key: str) -> int32: return 2
    @dispatch
    def __getitem__[T: Reader](self, key: T) -> int32: return 1
def run(p: Pick, g: Gauge) -> None:
    print(p[g])
""", r"No matching overload for '__getitem__' with argument types \(Gauge\)"),
    # '+=' through an overloaded __iadd__.
    ("""
class Acc:
    @dispatch
    def __iadd__(self, other: Reader) -> "Acc": return self
    @dispatch
    def __iadd__(self, other: str) -> "Acc": return self
def run(a: Acc, g: Gauge) -> None:
    a += g
""", r"Type mismatch in '\+=' operand: expected Reader or str, got Gauge"),
    # '+=' falling back to the binary operator.
    ("""
class Acc:
    def __add__(self, other: Reader) -> int32: return 1
def run(a: Acc, g: Gauge) -> None:
    a += g
""", r"Operator '\+=' is not supported for Acc"),
    # A callback-bearing set, noted from the call's argument types.
    ("""
@dispatch
def choose(f: Fn[[int32], int32], x: Reader) -> int32: return 1
@dispatch
def choose(f: Fn[[float], float], x: str) -> int32: return 2
def run(g: Gauge) -> None:
    print(choose(lambda x: x, g))
""", r"No matching overload for 'choose' with argument types \(Any, Gauge\)"),
    # A method's set: both variants state the one fact.
    ("""
class Pick:
    n: int32
    def __init__(self) -> None: self.n = 0
    @dispatch
    def choose(self, x: Reader) -> int32:
        self.n += 1
        return self.n
    @dispatch
    @readonly
    def choose(self, x: Reader) -> int32: return 2
def run(p: Pick, g: Gauge) -> None:
    print(p.choose(g))
""", r"No matching overload for 'choose' with argument types \(Gauge\)"),
])
def test_no_match_notes_the_plain_member(body: str, head: str) -> None:
    with pytest.raises(SemanticError, match="^" + head + _PLAIN_READ):
        _compile(_READER + body)


def test_membership_needle_missing_a_bound_is_refused_as_the_bound() -> None:
    # The bound the needle binds is the refusal, worded on the bound path;
    # no remedy, since declaring 'Gauge.read' does not make it compile
    # (BUGS.md#generic-contains-needle-typed-as-type-param).
    with pytest.raises(SemanticError,
                       match=r"^Type argument 'Gauge' does not satisfy bound "
                             r"'Reader' for type parameter 'T' of "
                             r"'__contains__': 'Gauge' fills the @readonly "
                             r"'read' of 'Reader' with a plain method$"):
        _compile(_READER + """
class Bag:
    def __contains__[T: Reader](self, x: T) -> bool: return True
def run(b: Bag, g: Gauge) -> None:
    print(g in b)
""")


@pytest.mark.parametrize("variants, expected", [
    # The one variant left after the class bound takes no needle.
    ("""
    @dispatch
    def __contains__(self) -> bool: return False
""", r"'__contains__' takes no argument, got int32$"),
    # It takes two: the needle converts to its first parameter, yet CPython
    # still calls `__contains__`, so iteration does not answer.
    ("""
    @dispatch
    def __contains__[U](self, x: int32, extra: U) -> bool: return False
""", r"expected __contains__\(x: int32, extra: U\), got int32"),
    # Its one parameter is keyword-only.
    ("""
    @dispatch
    def __contains__(self, *, x: int32) -> bool: return False
""", r"expected __contains__\(\*, x: int32\), got int32"),
])
def test_membership_reaching_no_needle_taker_is_refused(
        variants: str, expected: str) -> None:
    # A class defining `__contains__` answers membership through it alone:
    # no variant taking the needle refuses, it never iterates.
    with pytest.raises(SemanticError,
                       match=r"^Type mismatch in membership test: "
                             + expected):
        _compile(_READER + """
from typing import Iterator
class Bag[T]:
    def __init__(self) -> None: pass
    @dispatch
    def __contains__[T: Reader](self, k: str) -> bool: return True
""" + variants + """
    def __iter__(self) -> Iterator[int32]: return iter(range(4))
def run(b: Bag[Gauge]) -> bool:
    return int32(3) in b
""")


_TIED_BAG = """
from tpy import int8, int64
class Bag[T]:
    @dispatch
    def __contains__[T: Reader](self, x: int64 | None) -> bool:
        return True
    @dispatch
    def __contains__[T: Reader](self, x: int64) -> bool:
        return False
def contains(b: Bag[Gauge], x: int8) -> bool:
    return x in b
"""


def test_membership_tie_between_bound_excluded_variants_is_refused() -> None:
    # Both variants miss the class bound: the tie among them names no one
    # bound, and the membership is a plain mismatch.
    with pytest.raises(SemanticError,
                       match=r"^Type mismatch in membership test: expected "
                             r"int64 \| None or int64, got int8"
                             + _PLAIN_READ):
        _compile(_READER + _TIED_BAG)


def test_membership_tie_between_bound_meeting_variants_is_ambiguous() -> None:
    with pytest.raises(SemanticError,
                       match=r"^Ambiguous overload for '__contains__'"):
        _compile(_READER.replace(
            "    def read(self) -> int32: return 7",
            "    @readonly\n    def read(self) -> int32: return 7")
            + _TIED_BAG)


def test_membership_names_a_reference_parameter_bare() -> None:
    with pytest.raises(SemanticError, match="membership test") as e:
        _compile(_READER + """
class Bag:
    def __contains__(self, x: Gauge) -> bool: return True
def run(b: Bag) -> None:
    print(1 in b)
""")
    assert "Ref[" not in str(e.value)


@pytest.mark.parametrize("body", [
    # The one __contains__ is out of the ranking and takes no needle.
    """
class Bag[T]:
    def __contains__[T: Reader](self) -> bool: return True
def run(b: Bag[Gauge]) -> bool:
    return int32(3) in b
""",
    # Its reference parameter is spelled as the user wrote it.
    """
class Bag[T]:
    def __contains__[T: Reader](self, x: Gauge) -> bool: return True
def run(b: Bag[Gauge]) -> bool:
    return int32(3) in b
""",
])
def test_membership_past_a_missed_class_bound_is_a_plain_mismatch(
        body: str) -> None:
    with pytest.raises(SemanticError,
                       match="^Type mismatch in membership test") as e:
        _compile(_READER + body)
    assert "Ref[" not in str(e.value)


def test_membership_variant_needing_two_arguments_has_no_remedy() -> None:
    # Declaring `read` @readonly would not let the needle alone reach it.
    with pytest.raises(SemanticError,
                       match=r"^Type mismatch in membership test: expected "
                             r"__contains__\(x: Reader, extra: int32\), "
                             r"got Gauge$"):
        _compile(_READER + """
class Bag:
    def __contains__(self, x: Reader, extra: int32) -> bool: return True
def run(b: Bag, g: Gauge) -> bool:
    return g in b
""")


def test_membership_kwargs_variant_is_named_by_its_signature() -> None:
    # A `**kw` parameter takes no positional needle.
    with pytest.raises(SemanticError,
                       match=r"^Type mismatch in membership test: expected "
                             r"__contains__\(\*\*kw\), got Fields$"):
        _compile("""
from typing import TypedDict, Unpack
from tpy import int32
class Fields(TypedDict):
    x: int32
class Bag:
    def __contains__(self, **kw: Unpack[Fields]) -> bool: return False
def run(b: Bag, f: Fields) -> bool:
    return f in b
""")


@pytest.mark.parametrize("body, message", [
    # hash()'s Hashable bound.
    ("""
class Key:
    @readonly(False)
    def __hash__(self) -> int: return 0
def run() -> None:
    print(hash(Key()))
""", r"No matching overload for 'hash' with argument types \(Key\): "
     r"'Key' fills the @readonly '__hash__' of 'Hashable' with "
     r"'Key.__hash__', which is declared @readonly\(False\)"),
])
def test_builtin_refusal_names_the_member(body: str, message: str) -> None:
    with pytest.raises(SemanticError, match="^" + message):
        _compile(_READER + body)


_WRITING_TRUTH = (r"__(bool|len)__ must not modify the object: __bool__ and "
                  r"__len__ are always readonly; move the state change into "
                  r"a named method")


@pytest.mark.parametrize("body", [
    # a class's own
    """
class M:
    @readonly(False)
    def __len__(self) -> int32: return 0
""",
    # every parameter defaulted: the truth test can call it
    """
class M:
    @readonly(False)
    def __bool__(self, k: int32 = 0) -> bool: return True
""",
    # beside a readonly variant
    """
class M:
    @dispatch
    @readonly
    def __bool__(self) -> bool: return True
    @dispatch
    @readonly(False)
    def __bool__(self) -> bool: return False
""",
    # a `@native` binding's stub
    """
@native
class M:
    @native("tick")
    @readonly(False)
    def __len__(self) -> int32: ...
""",
    # a protocol requirement
    """
class P(Protocol):
    @readonly(False)
    def __bool__(self) -> bool: ...
""",
    # a consuming one that writes
    """
class M:
    @readonly(False)
    def __bool__(self: Own[Self]) -> bool: return True
""",
    # a `**kwargs` TypedDict whose keys are all defaulted
    """
class Opt(TypedDict, total=False):
    k: int32
class M:
    @readonly(False)
    def __len__(self, **kw: Unpack[Opt]) -> int32: return 0
""",
    # a property getter declared writable
    """
class M:
    @property
    @readonly(False)
    def __bool__(self) -> Callable[[], bool]: return lambda: True
""",
])
def test_writing_readonly_truth_dunder_refused(body: str) -> None:
    with pytest.raises(SemanticError, match="^" + _WRITING_TRUTH):
        _compile(_TRUTH_HEADER + body)


@pytest.mark.parametrize("body", [
    # a required argument: no truth test calls it
    """
class M:
    @readonly(False)
    def __bool__(self, k: int32) -> bool: return True
""",
    # a readonly consuming one writes nothing
    """
class M:
    def __len__(self: Own[Self]) -> int32: return 0
""",
    # a `**kwargs` TypedDict with a required key: no truth test calls it
    """
class Need(TypedDict):
    k: int32
class M:
    @readonly(False)
    def __bool__(self, **kw: Unpack[Need]) -> bool: return True
""",
    # an `auto_own[Self]` pair: its borrowing half is readonly
    """
class M:
    def __bool__(self: auto_own[Self]) -> bool: return True
""",
    # a property's getter pair
    """
class M:
    @property
    def __bool__(self) -> bool: return True
""",
    # an `@auto_readonly` pair: its mutable half runs the readonly body
    """
class M:
    @auto_readonly
    def __bool__(self) -> bool: return True
""",
])
def test_truth_dunder_writes_allowed(body: str) -> None:
    _compile(_TRUTH_HEADER + body)


_WRITING_COMPARISON = (r"__(eq|ne|lt|le|gt|ge)__ must not modify its operands: "
                       r"comparison methods \(__eq__, __ne__, __lt__, __le__, "
                       r"__gt__, __ge__\) are always readonly; move the state "
                       r"change into a named method")


@pytest.mark.parametrize("body", [
    # a class's own
    """
class M:
    @readonly(False)
    def __lt__(self, other: "M") -> bool: return True
""",
    # a generic class's
    """
class G[T]:
    @readonly(False)
    def __ge__(self, other: "G[T]") -> bool: return True
""",
    # an override of a readonly base dunder
    """
class B:
    def __eq__(self, other: "B") -> bool: return True
class D(B):
    @readonly(False)
    def __eq__(self, other: "B") -> bool: return False
""",
    # beside a readonly variant
    """
class M:
    @dispatch
    def __ne__(self, other: int32) -> bool: return True
    @dispatch
    @readonly(False)
    def __ne__(self, other: "M") -> bool: return False
""",
    # a consuming receiver
    """
class M:
    def __gt__(self: Own[Self], other: "M") -> bool: return True
""",
    # a `@native` binding's stub
    """
@native
class M:
    @readonly(False)
    def __le__(self, other: "M") -> bool: ...
""",
    # a protocol requirement
    """
class P(Protocol):
    @readonly(False)
    def __lt__(self, other: "P") -> bool: ...
""",
    # a protocol requirement with a consuming receiver
    """
class P(Protocol):
    def __eq__(self: Own[Self], other: Self) -> bool: ...
""",
    # a consumed argument, by `Self`
    """
class M:
    def __eq__(self, other: Own[Self]) -> bool: return True
""",
    # a consumed argument, by the class name
    """
class M:
    def __le__(self, other: Own["M"]) -> bool: return True
""",
    # a consumed argument under an Optional (an accepted cost:
    # BUGS.md#comparison-consuming-operand-refused)
    """
class M:
    def __eq__(self, other: Own["M"] | None) -> bool: return True
""",
    # a consumed pack element (BUGS.md#comparison-consuming-operand-refused)
    """
class M:
    def __eq__(self, *other: Own["M"]) -> bool: return True
""",
    # an open type parameter: an instantiation may be a reference type
    # (BUGS.md#comparison-consuming-operand-refused)
    """
class G[T]:
    def __eq__(self, other: Own[T]) -> bool: return True
""",
    # a protocol requirement with an `auto_own` receiver
    """
class P(Protocol):
    def __eq__(self: auto_own[Self], other: Self) -> bool: ...
""",
    # a protocol requirement's `Own` of a reference record declared later
    """
class P(Protocol):
    def __eq__(self, other: Own["Box"]) -> bool: ...
class Box:
    def __init__(self, n: int32) -> None:
        self.n = n
""",
    # a protocol rebinding the short name of an earlier one: each
    # declaration's own requirements are checked
    """
class R:
    def __init__(self, n: int32) -> None:
        self.n = n
@native("tpy::Sized")
class P(Protocol):
    def __eq__(self, other: Own[R]) -> bool: ...
@native("tpy::ValueType")
class P(Protocol):
    def f(self, other: int32) -> bool: ...
""",
])
def test_writing_comparison_dunder_refused(body: str) -> None:
    with pytest.raises(SemanticError, match="^" + _WRITING_COMPARISON):
        _compile(_TRUTH_HEADER + body)


@pytest.mark.parametrize("body", [
    # undecorated: implicitly readonly, receiver and argument
    """
class M:
    def __eq__(self, other: "M") -> bool: return True
""",
    # `@auto_readonly`: one readonly variant, no pair
    """
class M:
    @auto_readonly
    def __lt__(self, other: "M") -> bool: return True
""",
    # an `Own` of a value type moves nothing the caller sees
    """
class M:
    n: int32
    def __lt__(self, other: Own[int32]) -> bool: return self.n < other
""",
    # a `@native` binding's undecorated stub
    """
@native
class M:
    def __eq__(self, other: "M") -> bool: ...
""",
    # a spelled `self: readonly[Self]` that only reads
    """
class M:
    n: int32
    def __eq__(self: readonly[Self], other: "M") -> bool:
        return self.n == other.n
""",
    # a value `Own` under readonly
    """
class M:
    def __eq__(self, other: readonly[Own[int32]]) -> bool: return True
""",
    # a value `Own` under an Optional
    """
class M:
    def __eq__(self, other: Own[int32] | None) -> bool: return True
""",
    # a tuple of value `Own`s
    """
class M:
    def __eq__(self, other: tuple[Own[int32], Own[int32]]) -> bool:
        return True
""",
    # a pack of value `Own`s
    """
class M:
    def __eq__(self, *other: Own[int32]) -> bool: return True
""",
    # a value `Own` nested through an alias of one
    """
type Count = Own[int32]
class M:
    def __eq__(self, other: Own[Count]) -> bool: return True
""",
    # a pack of value `Own`s nested through an alias
    """
type Count = Own[int32]
class M:
    def __eq__(self, *other: Own[Count]) -> bool: return True
""",
    # a type parameter bounded `ValueType`
    """
class G[T: ValueType]:
    def __eq__(self, other: Own[T]) -> bool: return True
""",
    # a protocol requirement's `Own` of a ValueType record declared later
    """
class P(Protocol):
    def __eq__(self, other: Own["V"]) -> bool: ...
class V(ValueType):
    n: int32
    def __init__(self, n: int32) -> None:
        self.n = n
""",
    # protocols sharing a short name, with different requirement counts
    """
@native("tpy::Sized")
class P(Protocol):
    def __len__(self) -> int32: ...
@native("tpy::ValueType")
class P(Protocol):
    pass
""",
    # an `auto_readonly` argument: readonly, as the plain spelling
    """
class M:
    n: int32
    def __eq__(self, other: auto_readonly["M"]) -> bool:
        return self.n == other.n
""",
])
def test_readonly_comparison_dunder_allowed(body: str) -> None:
    _compile(_TRUTH_HEADER + body)


def test_comparison_dunder_readonly_self_keeps_argument_readonly() -> None:
    # `self: readonly[Self]` narrows nothing on a comparison dunder: the
    # argument stays readonly, so writing it is refused in the body.
    with pytest.raises(SemanticError, match="^Cannot mutate readonly reference"):
        _compile(_TRUTH_HEADER + """
class M:
    n: int32
    def __init__(self) -> None:
        self.n = 0
    def __eq__(self: readonly[Self], other: "M") -> bool:
        other.n += 1
        return True
""")


@pytest.mark.parametrize("receiver", [
    "@auto_readonly\n    def __eq__(self, other: \"M\")",
    "def __eq__(self: auto_readonly[Self], other: \"M\")",
    "def __eq__(self, other: auto_readonly[\"M\"])",
])
def test_comparison_dunder_auto_readonly_keeps_argument_readonly(
        receiver: str) -> None:
    # An `auto_readonly` comparison dunder gets no mutable half: the
    # argument is readonly as on the plain spelling.
    with pytest.raises(SemanticError, match="^Cannot mutate readonly reference"):
        _compile(_TRUTH_HEADER + f"""
class M:
    n: int32
    def __init__(self) -> None:
        self.n = 0
    {receiver} -> bool:
        other.n += 1
        return True
""")


def test_protocol_writing_comparison_dunder_reported_at_its_def() -> None:
    with pytest.raises(SemanticError, match="^" + _WRITING_COMPARISON) as e:
        _compile(_TRUTH_HEADER + """
class P(Protocol):
    def read(self) -> bool: ...
    @readonly(False)
    def __eq__(self, other: "P") -> bool: ...
""")
    assert e.value.loc is not None and e.value.loc.line == 9


_TRUTH_HEADER = """
from typing import Callable, Protocol, Self, TypedDict, Unpack
from tpy import Own, ValueType, auto_own, auto_readonly, dispatch, int32, readonly
from tpy.extern import native
"""


# A readonly type argument meets a protocol bound only through the members
# a readonly receiver may run: the signature is the contract, so a member
# not declared readonly does not meet it, whatever its body does. Every
# spelling of the call is refused as the concrete call on a `readonly[C]`
# is, naming the member.
_BOUND_SOURCE = """
from typing import Protocol, Self
from tpy import readonly, int32
class C:
    n: int32
    def __init__(self) -> None:
        self.n = 1
    def get(self) -> int32:
        return self.n
    def bump(self) -> None:
        self.n += 1
class Get(Protocol):
    def get(self) -> int32: ...
class Bump(Protocol):
    def bump(self) -> None: ...
def gen[T: Get](x: T) -> int32:
    return x.get()
def do_bump[T: Bump](x: T) -> None:
    x.bump()
def look[T: Bump](x: T) -> int32:
    return 1
def ro(c: readonly[C]) -> None:
    {call}
"""


@pytest.mark.parametrize("call, bound, member", [
    ("print(gen(c))", "Get", "get"),
    ("print(gen[readonly[C]](c))", "Get", "get"),
    ("do_bump(c)", "Bump", "bump"),
    ("print(look(c))", "Bump", "bump"),
])
def test_readonly_type_arg_meets_bound_through_readonly_members(
        call: str, bound: str, member: str) -> None:
    with pytest.raises(
            SemanticError,
            match=rf"Type argument 'readonly\[C\]' does not satisfy bound "
                  rf"'{bound}' .*: 'C\.{member}' is not declared readonly -- "
                  rf"if it does not write self, mark it '@readonly'"):
        _compile(_BOUND_SOURCE.replace("{call}", call))


def test_receiver_only_member_meets_bound_at_readonly_argument() -> None:
    # `self: readonly[Self]` declares the receiver alone: it meets the
    # bound although it writes another argument.
    _compile("""
from typing import Protocol, Self
from tpy import readonly, int32
class C:
    n: int32
    def __init__(self) -> None:
        self.n = 1
class Add(Protocol):
    def add(self, o: C) -> int32: ...
class A:
    n: int32
    def __init__(self) -> None:
        self.n = 1
    def add(self: readonly[Self], o: C) -> int32:
        o.n += self.n
        return o.n
def send[T: Add](a: T, o: C) -> int32:
    return a.add(o)
def main(a: readonly[A]) -> None:
    print(send(a, C()))
""")


def test_named_key_declaring_a_mutable_element_refused_over_a_readonly_source(
        ) -> None:
    # The element of a readonly source is readonly: a key declaring `P`
    # does not take it, so no `max` variant fits.
    with pytest.raises(SemanticError,
                       match=r"No matching overload for max\(readonly\[list\[P\]\], "
                             r"key=Fn\[\[P\], int\]\): type parameter T "
                             r"inferred as readonly\[P\] and P"):
        _compile("""
from tpy import readonly
class P:
    n: int
    def __init__(self, n: int) -> None:
        self.n = n
def kx(p: P) -> int:
    return p.n
def best(xs: readonly[list[P]]) -> int:
    return max(xs, key=kx).n
print(best([P(1)]))
""")


def test_generic_class_at_readonly_hands_back_readonly() -> None:
    # `Keep[readonly[Item]]` keeps `readonly` in its identity: what `get`
    # hands back is the caller's readonly object.
    with pytest.raises(SemanticError, match=r"Cannot mutate readonly reference"):
        _compile("""
from tpy import readonly
class Item:
    n: int
    def __init__(self, n: int) -> None:
        self.n = n
class Keep[T]:
    def __init__(self, v: T) -> None:
        self.v = v
    def get(self) -> T:
        return self.v
def ro(c: readonly[Item]) -> None:
    k = Keep[readonly[Item]](c)
    k.get().n = 1
ro(Item(2))
""")
