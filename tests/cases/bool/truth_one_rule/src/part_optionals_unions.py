# The truth test of an Optional (has a value AND the payload's truth) and of a
# union (the active member's truth), through bool() and `if`.
from enum import IntEnum
from typing import Any, Iterator
from tpy import int32, String, char, ValueType
from fixtures import Plain, Flag, Bag, Mode, Color


class Level(IntEnum):
    LOW = 0
    HIGH = 1


class Holder:
    def __init__(self, f: Flag | None) -> None:
        # the field holds its own Flag where CPython shares the argument's
        self.f = f  # tpyc: warning(/copies Flag \| None into field/)


def param(f: Flag | None) -> bool:
    # a borrowed Optional parameter
    return bool(f)  # tpyc: ok


def local(n: int32) -> bool:
    f: Flag | None = None
    if n > 0:
        f = Flag(n > 1)
    return bool(f)  # tpyc: ok


def get(h: Holder) -> Flag | None:
    return h.f


def call_result(h: Holder) -> bool:
    # a call result, evaluated once
    return bool(get(h))  # tpyc: ok


def field(h: Holder) -> bool:
    return bool(h.f)


def union(u: Flag | Bag) -> bool:
    # a reference union: the active member's truth
    return bool(u)  # tpyc: ok


def value_union(v: int32 | str) -> bool:
    return bool(v)  # tpyc: ok


def value_union_tests(v: int32 | str) -> str:
    # a value union at `if`, `while`, `assert`, `not` and a ternary: its
    # active value's truth, as `bool(v)`
    w = ""
    while v:  # tpyc: ok
        w = "w"
        break
    if v:  # tpyc: ok
        assert v  # tpyc: ok
        return f"if {not v} {1 if v else 0}{w}"  # tpyc: ok
    return f"else {not v} {1 if v else 0}{w}"  # tpyc: ok


def narrowed_value_union() -> None:
    # a value union local its assignment narrowed: `not` tests the value it
    # holds, as `if` does
    u: int32 | str = "x"
    b = not u  # tpyc: ok
    z: int32 | str = 0
    print("opt narrowed value union", not u, b, not z)  # tpyc: ok


def values() -> None:
    o: int32 | None = 0
    n: int32 | None = None
    k: int32 | None = 3
    print("opt value", bool(o), bool(n), bool(k))  # tpyc: ok
    s: str | None = ""
    print("opt str", bool(s))
    # the zero member of an int-mixin enum is false inside an Optional too
    m: Mode | None = Mode.OFF
    print("opt enum", bool(m))  # tpyc: ok
    print("opt value union", value_union(""), value_union(4), value_union(0))
    print("opt value union tests", value_union_tests(""), value_union_tests("a"),
          value_union_tests(0), value_union_tests(7))
    narrowed_value_union()


def borrowed() -> None:
    off = Flag(False)
    h = Holder(off)
    print("opt borrowed", param(off), param(Flag(True)), param(None))
    print("opt borrowed", local(0), local(1), local(2))
    print("opt borrowed", call_result(h), field(h))
    print("opt union", union(Flag(False)), union(Bag(2)), union(Bag(0)))
    # the payload's later state is what the test reads
    off.on = True
    print("opt borrowed later", param(off))


def text_conditions(st: String | None, bs: bytes | None) -> None:
    # a String / bytes Optional parameter: has a value and is non-empty
    if st:  # tpyc: warning(/Truthiness check on optional value/)
        print("opt if String")
    else:
        print("opt if String empty")
    if bs:  # tpyc: warning(/Truthiness check on optional value/)
        print("opt if bytes")


def enum_condition(o: Level | None) -> str:
    # an IntEnum's zero member is falsy, so the test excludes more than None
    if o:  # tpyc: warning(/Truthiness check on optional value/)
        return "t"
    return "f"


def conditions() -> None:
    text_conditions(String(""), b"x")
    text_conditions(None, b"")
    print("opt if IntEnum", enum_condition(Level.LOW), enum_condition(Level.HIGH), enum_condition(None))


def boxed() -> None:
    # an Any payload answers its own truth test
    a: Any = Flag(False)
    if not a:
        print("opt any falsy")
    e: Any = ""
    print("opt any", bool(e), bool(a))


def always_true(c: Color | None, ch: char | None) -> str:
    # every plain-Enum member and every char is true: no value-truth warning
    r = ""
    if c:  # tpyc: ok
        r += "enum "
    if ch:  # tpyc: ok
        r += "char"
    return r


def enum_members() -> None:
    # a plain-Enum zero member inside an Optional is true
    z: Color | None = Color.BLACK
    print("opt plain enum", bool(z), always_true(Color.BLACK, char("\0")), always_true(None, None))
    if z:
        print("opt plain enum if")


def box_param(f: Flag | None) -> bool:
    # Any boxing a live borrowed Optional parameter
    a: Any = f
    return bool(a)


def any_payloads() -> None:
    print("opt any boxed", box_param(Flag(False)), box_param(None), box_param(Flag(True)))
    xs: list[Any] = [0, "", Flag(True)]
    print("opt any all", all(xs), any(xs), len(list(filter(None, xs))))  # tpyc: ok


def narrowed_builtin(x: Flag | int32 | bool) -> bool:
    # a borrowed union narrowed to its builtin members: each member's value
    if not isinstance(x, Flag):
        return bool(x)  # tpyc: ok
    return False


class Sz(ValueType):
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __len__(self) -> int32:
        return self.n


class Vb(ValueType):
    v: bool

    def __init__(self, v: bool) -> None:
        self.v = v

    def __bool__(self) -> bool:
        return self.v


made: list[int32] = []


def mk_sz(n: int32) -> Sz | None:
    made.append(n)
    if n < 0:
        return None
    return Sz(n)


def mk_vb(v: bool) -> Vb | None:
    made.append(9)
    return Vb(v)


def held_tests(ks: list[int32]) -> Iterator[bool]:
    for k in ks:
        # a generator body: the held test in a resumable frame
        yield bool(mk_sz(k))  # tpyc: ok


def value_results() -> None:
    # a value-type Optional call result, held once for its test
    print("opt value result", "t" if mk_sz(0) else "f", "t" if mk_sz(2) else "f", bool(mk_sz(-1)), not mk_vb(True), not mk_vb(False), len(made))  # tpyc: ok
    made.clear()
    # an `if` head, and a short-circuit operand evaluated only when reached
    if mk_sz(3) and not (len(made) > 5 and mk_sz(7)):  # tpyc: ok
        print("opt value if", made)
    print("opt value gen", list(held_tests([0, 4, -1])), made)


def main() -> None:
    on = Flag(True)
    zero = 0
    three = 3
    no = False
    yes = True
    print("opt narrowed builtin", narrowed_builtin(on), narrowed_builtin(zero), narrowed_builtin(three), narrowed_builtin(no), narrowed_builtin(yes))
    values()
    borrowed()
    conditions()
    boxed()
    enum_members()
    any_payloads()
    value_results()
