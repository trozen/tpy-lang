# `bool()` of a select whose operands are builtins answers by the builtin
# truth of the value it yields; a ternary whose arms are groups is tested
# arm by arm; a held comparison operand never takes a user's name.
from tpy import int32


class A:
    def __init__(self, t: str, v: bool) -> None:
        self.t = t
        self.v = v

    def __bool__(self) -> bool:
        print("A", self.t)
        return self.v


def scalar_ternary(x: int32, y: int32, f: bool) -> bool:
    # the bool of the chosen int, not the int compared to `true`
    return bool(x if f else y) == True  # tpyc: ok


def str_or_literal(x: str) -> bool:
    # a str literal operand: the builtin truth of the selected str
    return bool(x or "a")  # tpyc: ok


def emit() -> int32:
    print("emit")
    return 3


def display_leaf(xs: list[int32]) -> bool:
    # a list display operand is built only when the test reaches it
    return bool(xs or [emit()])  # tpyc: ok


def first(empty: bool) -> str:
    return "" if empty else "x"


def str_call_or(empty: bool, other: str) -> bool:
    # an owned call result beside a str parameter: the parameter is
    # copied to join them (BUGS.md#str-annotated-select-binding-copies)
    return bool(first(empty) or other)  # tpyc: ok


def group_arms(a: A, b: A, f: bool) -> bool:
    # each arm a group: the test jumps inside the arm it takes
    return bool((a or b) if f else (b or a))  # tpyc: ok


def ternary_arms(a: A, b: A, f: bool, g: bool) -> bool:
    # nested ternary arms, each tested arm by arm
    return bool((a if g else b) if f else (b if g else a))  # tpyc: ok


def bump(x: int32) -> int32:
    return x + 1


def cmp_named(__cmp_0: int32) -> bool:
    # a held middle operand next to a parameter spelled like the hold
    return 0 < bump(1) < __cmp_0  # tpyc: ok


def cmp_inside(__cmp_0: int32) -> bool:
    # the parameter read inside the held operand itself
    return 0 < bump(__cmp_0) < 5  # tpyc: ok


def main() -> None:
    print("tested scalar", scalar_ternary(4, 0, True), scalar_ternary(4, 0, False))
    print("tested str literal", str_or_literal(""), str_or_literal("x"))
    d = display_leaf([])
    print("tested display", d, display_leaf([1]))
    print("tested str call", str_call_or(True, ""), str_call_or(True, "q"),
          str_call_or(False, ""))
    g = group_arms(A("a", False), A("b", True), True)
    print("tested group arms", g)
    t = ternary_arms(A("a", False), A("b", True), True, True)
    print("tested ternary arms", t)
    print("tested cmp name", cmp_named(5), cmp_named(2), cmp_inside(1), cmp_inside(4))
