# Review fixes: a retargeted method clone calls the new field's callable;
# helper keywords are labelled by the parameter they name; a helper typed by
# a TypeInfo; a helper only a losing overload candidate reaches
# is never compiled; `first_param` is a leading `*args`; a per-call
# parameter default filled in a pasted call and in a helper body; a macro
# call through a module alias.
from typing import Callable

from tpy import dispatch, int32
from hdep import Wait
from rvm import emit, first_name, kw_swap, paste, same_typed, second, wait_ms
import part_dotted


class P:
    first: list[Callable[[int32], int32]]
    second: list[Callable[[int32], int32]]

    def __init__(self) -> None:
        self.first = []
        self.second = []
        self.first.append(lambda x: x + 10)
        self.second.append(lambda x: x + 20)


class C:
    n: int32

    def __init__(self) -> None:
        self.n = 11


@dispatch
def run[R](f: Callable[[C], R]) -> R:
    return f(C())


@dispatch
def run[R](f: Callable[[str], R]) -> R:
    return f("abc")


def packed(*args: int32) -> str:
    # the pack is the first declared parameter
    return first_name()  # tpyc: ok


def packed_kw(*args: int32, flag: bool = True) -> str:
    return first_name()  # tpyc: ok


def main() -> None:
    p = P()
    # `p.first[0](1)` rebuilt as `p.second[0](1)`
    print("retarget method clone", second(p.first[0](1)), p.second[0](1))  # tpyc: ok
    print("helper keyword labels", kw_swap(2))  # tpyc: ok
    k: int32 = 5
    print("helper typed by TypeInfo", same_typed(k))  # tpyc: ok
    # only the `str` candidate, which loses, reaches `emit(2)`
    print("helper in a losing candidate",  # tpyc: ok
          run(lambda x: (emit(2) if isinstance(x, str) else 0) + x.n))
    print("helper after the trial", emit(7))  # tpyc: ok
    print("first_param pack", packed(1), packed_kw(2))
    Gap = 0  # a caller local spelled like the default's class
    w = paste(Wait(1))  # tpyc: ok
    print("per-call default", w.g.ms, wait_ms(2), Gap)  # tpyc: ok
    part_dotted.main()


main()
