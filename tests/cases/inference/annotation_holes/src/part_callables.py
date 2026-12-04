# Callable holes as their spelled twins, printed beside them: a `None`
# result, a Send / Sync marker over the callable, an open composite result
# keeping its spelled children, a lambda nested in an open result, a class
# constructing an open result, a body building a generator expression, a
# wide literal result.
from typing import Callable

from tpy import Own, Send, Sync, int32


def inc(x: int32) -> int32:
    return x + 1


def show(x: int32) -> None:
    print("show:", x)


class Counter:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def results() -> None:
    # A `None` result is the `-> None` the source spells there.
    f: Callable[[int32], _] = show  # tpyc: type(/Callable\[\[int32\], None\]/)
    f_t: Callable[[int32], None] = show
    g: Callable[[int32], _] = lambda x: print("lambda:", x)  # tpyc: type(/Callable\[\[int32\], None\]/)
    g_t: Callable[[int32], None] = lambda x: print("lambda:", x)
    f(1)
    f_t(2)
    g(3)
    g_t(4)


def markers() -> None:
    # The marker constrains the conversion only: the spelled `int32`
    # still types the lambda's parameter.
    s: Send[Callable[[int32], _]] = lambda x: x + 1  # tpyc: ok
    s_t: Send[Callable[[int32], int32]] = lambda x: x + 1
    y: Sync[Callable[[int32], _]] = inc  # tpyc: ok
    y_t: Sync[Callable[[int32], int32]] = inc
    print("markers:", s(2), s_t(2), y(3), y_t(3))


def composite() -> None:
    # The spelled `list[int32]` value types the empty list.
    d: Callable[[int32], Own[dict[_, list[int32]]]] = lambda x: {x: []}  # tpyc: ok
    d_t: Callable[[int32], Own[dict[int32, list[int32]]]] = lambda x: {x: []}
    # The spelled callable element types the nested lambda.
    n: Callable[[int32], tuple[_, Callable[[int32], int32]]] = lambda x: (x, lambda y: y + 1)  # tpyc: ok
    n_t: Callable[[int32], tuple[int32, Callable[[int32], int32]]] = lambda x: (x, lambda y: y + 1)
    print("composite:", d(2), d_t(2), n(1)[1](2), n_t(1)[1](2))


def bodies() -> None:
    # The class constructs the result the hole leaves to it.
    mk: Callable[[int32], Own[_]] = Counter  # tpyc: type(/Callable\[\[int32\], Own\[Counter\]\]/)
    mk_t: Callable[[int32], Own[Counter]] = Counter
    c = mk(1)
    c.n += 1
    print("callable class:", c.n, mk_t(1).n)
    # One generator frame for the lambda's generator expression.
    s: Callable[[int32], _] = lambda x: sum(i for i in range(x))  # tpyc: type(/Callable\[\[int32\], int32\]/)
    s_t: Callable[[int32], int32] = lambda x: sum(i for i in range(x))
    print("callable genexpr:", s(4), s_t(4))
    # A wide literal result warns once, as `x: _ = 5000000000` does.
    w: Callable[[int32], _] = lambda x: 5000000000  # tpyc: warning(/Integer literal 5000000000 is outside default int32 range/)
    o: Callable[[int32], _ | None] = lambda x: 5000000000  # tpyc: warning(/Integer literal 5000000000 is outside default int32 range/)
    print("callable wide:", w(1), o(1))


def main() -> None:
    results()
    markers()
    composite()
    bodies()
