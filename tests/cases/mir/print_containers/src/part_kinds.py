# A set, an Array and a Span print as a list does: their elements are plain
# values, so the body is analyzed. `str()`, `repr()` and `__repr__` of a list
# of ints too.
from tpy import Array, Span, int32, readonly
from fixtures import grow


# kinds: a set, an Array and a Span printed; nothing mutates them: silent
def kinds(s: set[int32], a: Array[int32, 3], xs: list[int32]) -> None:  # tpyc: mir(covered)
    sp: Span[readonly[int32]] = xs[0:2]
    print("kinds:", s, a, sp)  # tpyc: ok


# span_hazard: the list the printed Span views may grow first (guard false here)
def span_hazard(xs: list[int32], big: bool) -> None:  # tpyc: mir(conflict /replacement/)
    sp: Span[int32] = xs[0:2]
    if big:
        grow(xs)  # tpyc: warning(/Passing borrowed container 'xs'/) warning(/'sp' still views them/)
    print("span_hazard:", sp)


# formatted: `str(xs)` and `xs.__repr__()` over plain values stay analyzed
def formatted(xs: list[int32]) -> None:  # tpyc: mir(covered)
    print("formatted:", str(xs), xs.__repr__())  # tpyc: ok


# repr_plain: `repr(xs)` over plain values stays analyzed
def repr_plain(xs: list[int32]) -> None:  # tpyc: mir(covered)
    print("repr_plain:", repr(xs))  # tpyc: ok


def main() -> None:
    a = Array[int32, 3]([1, 2, 3])
    kinds({5}, a, [1, 2, 3])
    span_hazard([1, 2, 3], False)
    formatted([1, 2])
    repr_plain([3, 4])
