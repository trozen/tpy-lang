# A call macro at a closed part of a generic call's parameter sees that part's
# type while the call still infers its type parameter, as at the explicit
# call `pick[int32](...)` and at the holed declaration's spelled part; each
# call site expands once.
from typing import Callable

from hintmac import expansions, hinted
from tpy import int32


def pick[H](t: tuple[H, int32]) -> int32:
    return t[1]


def call[H](c: Callable[[int32], H]) -> H:
    return c(2)


def lambdas() -> None:
    # A lambda's body expands once, though the lambda meets the probe's
    # open slot before the filled one.
    f: Callable[[int32], _] = lambda x: expansions("f")
    f_t: Callable[[int32], int32] = lambda x: expansions("f_t")
    print("lambda once:", f(1), f_t(1), call(lambda x: expansions("call")),
          call[int32](lambda x: expansions("explicit")))
    # The closed part of an open lambda result is the macro's slot.
    h: Callable[[int32], tuple[_, int32]] = lambda x: (x, hinted())
    h_t: Callable[[int32], tuple[int32, int32]] = lambda x: (x, hinted())
    print("lambda part:", h(1)[1], h_t(1)[1])
    # Holed tuple and dict elements expand once each.
    t: tuple[_, int32] = (expansions("t0"), expansions("t1"))
    d: dict[_, int32] = {"a": expansions("d")}
    print("elements once:", t, d)


def main() -> None:
    # The inferred call: the spelled `int32` element is the macro's slot.
    print("inferred:", pick((1, hinted())))
    print("explicit:", pick[int32]((1, hinted())))
    t: tuple[_, int32] = (1, hinted())
    print("declaration:", t[1])
    # A whole `_` gives no type, as the unannotated binding does.
    x: _ = hinted()
    y = hinted()
    print("whole:", x, y)
    lambdas()


main()
