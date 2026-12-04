# A generic call's argument is typed by the parameter's closed parts while
# its type parameters are still inferred: a lambda or named function at
# `Callable[[int32], H]`, and the call twins of holed declarations.
from typing import Callable

from tpy import Own, Send, Sync, int32

import part_slots


def inc(x: int32) -> int32:
    return x + 1


def g[H](c: Callable[[int32], H]) -> H:
    return c(2)


class K:
    def m[H](self, c: Callable[[int32], H]) -> H:
        return c(3)


class Holder[H]:
    v: H

    def __init__(self, c: Callable[[int32], H]) -> None:
        # Warned in the generic body, so the explicit `Holder[int32](...)`
        # instantiates the same warning.
        self.v = c(4)  # tpyc: warning(/may copy H/)


def first_len[H](d: dict[H, list[int32]]) -> int:
    return len(d)


# A marker over the callable slot constrains the conversion only.
def sent[H](c: Send[Callable[[int32], H]]) -> H:
    return c(5)


def synced[H](c: Sync[Callable[[int32], H]]) -> H:
    return c(6)


# An open composite result: the spelled `list[int32]` types the empty list.
def built[H](c: Callable[[int32], Own[dict[H, list[int32]]]]) -> int:
    return len(c(7))


# A lambda in an open result takes the spelled callable element.
def paired[H](f: Callable[[int32], tuple[H, Callable[[int32], int32]]]) -> int32:
    a, g = f(1)
    return g(2)


def selects(c: bool, d0: dict[str, list[int32]]) -> None:
    # A conditional of two dict literals: the spelled `list[int32]` types
    # the empty list, as at `d: dict[_, list[int32]] = ...`.
    print("select:", first_len({"a": []} if c else {"b": [1]}))
    # An `or` select whose literal operand takes the same hint.
    print("or:", first_len(d0 or {"b": []}))
    # An `and` select likewise.
    print("and:", first_len(d0 and {"z": []}))


def main() -> None:
    # Free function: the lambda's parameter is the spelled `int32`.
    print("function:", g(lambda x: x + 1), g(inc))
    # Method and constructor callees take the same hint.
    k = K()
    print("method:", k.m(lambda x: x * 2), k.m(inc))
    h = Holder(lambda x: x * 10)
    h2 = Holder(inc)
    print("constructor:", h.v, h2.v)
    selects(True, {})
    selects(False, {"a": [1], "c": []})
    print("markers:", sent(lambda x: x + 1), sent(inc),
          synced(lambda x: x * 2), synced(inc))
    print("composite:", built(lambda x: {x: []}))
    print("nested:", paired(lambda x: (x, lambda y: y + 1)))
    part_slots.main()


main()
