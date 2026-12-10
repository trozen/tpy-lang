# A decided ternary's live part replaces it in every slot of its holder,
# including the nodes analysis builds from the holder's operands.
from typing import Callable
from tpy import Own, dispatch


class Bag:
    def __init__(self, n: int) -> None:
        self.n = n

    def __contains__(self, x: int) -> bool:
        return x == self.n


class Dyn:
    def __init__(self, v: int) -> None:
        self.v = v

    def __getattr__(self, name: str) -> int:
        return self.v


def inc(x: int) -> int:
    return x + 1


class App:
    callbacks: list[Callable[[int], int]]

    def __init__(self) -> None:
        self.callbacks = [inc]


class Ctx:
    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __enter__(self) -> str:
        return self.tag

    def __exit__(self, t: None, v: None, tb: None) -> None:
        pass


@dispatch
def shown(v: bool) -> str:
    return "bool"


@dispatch
def shown(v: int) -> str:
    return "int"


@dispatch
def shown(v: str) -> str:
    return "str"


def mid() -> int:
    print("mid")
    return 1


def mkbag() -> Own[Bag]:
    print("mkbag")
    return Bag(3)


def keep(x: int) -> bool:
    print("keep", x)
    return x > 0


def membership(n: int) -> None:
    # the `in` operand is also the receiver of the `__contains__` call;
    # mkbag() runs once
    r = shown(n in (mkbag() if True else "dead"))  # tpyc: ok
    print("contains", r)
    xs = [1, 2]
    s = shown((n if True else "dead") in xs)  # tpyc: ok
    print("contains list", s)


def chained() -> None:
    # the middle operand is also in both compared pairs; mid() runs once
    r = shown(0 < (mid() if True else 99) < 2)  # tpyc: ok
    print("chained", r)


def dyn_attr(d: Dyn) -> None:
    # the receiver is also the receiver of the `__getattr__` call
    r = shown((d if True else "dead").foo)  # tpyc: ok
    print("dyn attr", r)


def indexed_callable(app: App) -> None:
    # the receiver is also in the indexed callee
    r = (app if True else "dead").callbacks[0](2)  # tpyc: ok
    print("indexed callable", r)


def fields_items_arms(n: int) -> None:
    # a decided ternary in an f-string field, a `with` item and a match arm
    print(f"fstring {n if True else 'dead'}")  # tpyc: ok
    with (Ctx("with") if True else Ctx("dead")) as tag:  # tpyc: ok
        print(tag)
    match n:
        case 3 if (n > 0 if True else False):  # tpyc: ok
            print("match arm")
        case _:
            print("match other")


def mixed_filters() -> None:
    # the decided filters drop out; keep() runs once per element, in order
    ys = [x for x in [-1, 0, 1, 2] if not False if keep(x) if not False]  # tpyc: ok
    print("filters", ys)


def main() -> None:
    membership(3)
    chained()
    dyn_attr(Dyn(7))
    indexed_callable(App())
    fields_items_arms(3)
    mixed_filters()
