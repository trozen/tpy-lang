# The left operand is a builtin, or both are subclasses of one.
from tpy import int32, readonly


class S(str):  # tpyc: warning(/hides 'str.__lt__'/)
    def __lt__(self, o: str) -> bool:
        print("S.lt")
        return False


class T(S):  # tpyc: warning(/hides 'S.__lt__'/)
    def __lt__(self, o: S) -> bool:
        print("T.lt")
        return False


class Plain(str):
    pass


class Never(str):  # tpyc: warning(/hides 'str.__eq__'/)
    def __eq__(self, o: "Never") -> bool:
        return False


class Never2(Never):
    pass


class I(int):  # tpyc: warning(/hides 'int.__lt__'/)
    def __lt__(self, o: int) -> bool:
        print("I.lt")
        return False


def of_str(a: str, s: S) -> None:
    gt = a > s  # S.__lt__: str's own __gt__ is no operator of its own
    local = "c"  # a view local, whose storage is decided later
    late = local > s
    print("str", gt, late)


def of_subclasses(s: S, t: T) -> None:
    deeper = s > t  # T.__lt__
    print("subclasses", deeper)


def of_inherited(a: str, p: Plain) -> None:
    print("plain", a > p, a == p, a != p)


def of_readonly(a: Never, b: readonly[Never2]) -> None:
    # Python runs str's __ne__: BUGS.md#subclass-ne-runs-own-eq
    ne = a != b
    print("readonly", ne)


class Loud(int):  # tpyc: warning(/hides 'int.__lt__'/)
    def __lt__(self, o: int) -> bool:
        print("Loud.lt against", o)
        return False


# Two of one class: the left operand's own method runs, whichever is readonly.
# The warnings are right: `o` is an `int` in it, so an `o < n` there would run
# `int.__lt__`, not `Loud.__lt__`.
def readonly_left(a: readonly[Loud], b: Loud) -> None:
    lt = a < b
    swapped = b < a
    print("readonly left", lt, swapped)


def readonly_right(a: Loud, b: readonly[Loud]) -> None:
    lt = a < b
    swapped = b < a
    print("readonly right", lt, swapped)


def readonly_neither(a: Loud, b: Loud) -> None:
    lt = a < b
    swapped = b < a
    print("readonly neither", lt, swapped)


def of_int(n: int, i: I) -> None:
    gt = n > i  # I.__lt__
    print("int", gt)


def of_optional_left(n: int | None, i: I) -> None:
    if n is not None:
        gt = n > i
        print("optional left", gt)


def main() -> None:
    of_str("c", S("b"))
    of_subclasses(S("b"), T("a"))
    of_inherited("b", Plain("a"))
    of_readonly(Never("a"), Never2("b"))
    readonly_left(Loud(1), Loud(2))
    readonly_right(Loud(1), Loud(2))
    readonly_neither(Loud(1), Loud(2))
    of_int(9, I(5))
    of_optional_left(9, I(5))
