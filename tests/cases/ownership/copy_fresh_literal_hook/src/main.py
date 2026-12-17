# copy() of a fresh container is a real copy: each element's `__copy__` runs
# once; a literal of one new hooked element moves it in, running no hook.
from tpy import Own, copy, int32

from fixtures import C
import part_hooks
import part_temporary


class K:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v

    def __copy__(self) -> Own["K"]:
        return K(self.v + 100)

    def __eq__(self, other: "K") -> bool:
        return self.v == other.v

    def __hash__(self) -> int:
        return hash(self.v)


def mkd() -> Own[dict[int32, C]]:
    return {1: C(2)}


def mkl() -> Own[list[C]]:
    return [C(3)]


def main() -> None:
    # a dict literal: built by moving its new element, copied once.
    print("dict", copy({1: C(2)})[1].v)  # tpyc: ok
    # a set literal.
    for k in copy({K(2)}):  # tpyc: ok
        print("set", k.v)
    # a list literal settled as an array: spelled as its type, then copied.
    print("array", copy([C(2)])[0].v)  # tpyc: ok
    # a list literal settled as a vector.
    xs = copy([C(4)])  # tpyc: ok
    xs.append(C(5))
    print("vector", xs[0].v, len(xs))
    # a call returning a literal.
    print("call dict", copy(mkd())[1].v)  # tpyc: ok
    print("call list", copy(mkl())[0].v)  # tpyc: ok
    # a literal of one new element runs no hook: a list, a dict, a set.
    ys = [C(10)]  # tpyc: ok
    print("literal", ys[0].v)
    d = {1: C(11)}  # tpyc: ok
    print("literal dict", d[1].v)
    ks = {K(12)}  # tpyc: ok
    for k in ks:
        print("literal set", k.v)
    # a literal of values copies nothing observable.
    ns = copy([1, 2])  # tpyc: ok
    ns.append(3)
    print("values", len(ns))
    part_temporary.main()
    part_hooks.main()


main()
