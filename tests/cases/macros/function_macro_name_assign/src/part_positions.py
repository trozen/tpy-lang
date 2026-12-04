# Macro-built rebindings in a method and a generator, the `Assign(Name, v)`
# node a macro constructs itself, a `global`-declared name, and a binding
# the macro builds as an assignment and then annotates, and a macro stacked
# over the one building `Assign(Name, v)`.
from typing import Iterator

from bindmacros import (
    sees_no_raw_assign, to_assign, to_raw_assign, typed_by_macro,
)
from fixtures import opt
from tpy import int32

g_count = 0


class K:
    k: int32

    def __init__(self) -> None:
        self.k = 1

    @to_assign
    def run(self) -> None:
        # In a method.
        r_b = opt(self.k)
        r_b = None  # tpyc: ok
        print("method:", r_b)


@to_assign
def gen() -> Iterator[int32]:
    # In a generator, across a yield.
    r_g: list[int32] = [1]
    alias = r_g
    yield 1
    r_g = [2]  # tpyc: ok
    alias.append(3)
    print("generator:", r_g, alias)
    yield 2


@to_raw_assign
def raw_assign() -> None:
    # `Assign(Name("r_l"), v)` constructed by the macro.
    r_l: list[int32] = [1]
    l2 = r_l
    r_l = [6]  # tpyc: ok
    l2.append(9)
    print("raw_assign:", r_l, l2)


@sees_no_raw_assign
@to_raw_assign
def stacked() -> None:
    # The outer macro sees the inner one's `Assign(Name, v)` as the binding.
    r_n = 1
    r_n = 2  # tpyc: ok
    print("stacked:", r_n)


@to_assign
def bump_global() -> None:
    # A `global`-declared name written by the macro-built node.
    global g_count
    g_count = g_count + 5  # tpyc: ok


@typed_by_macro
def typed_total() -> None:
    # Built with ast.assign, then given int64 by annotate_local: it declares.
    t_total = 0  # tpyc: ok
    t_total += 3000000000
    print("annotate_local:", t_total)


def main() -> None:
    K().run()
    for x in gen():
        print("generator: yield", x)
    raw_assign()
    stacked()
    bump_global()
    bump_global()
    print("global:", g_count)
    typed_total()
