# Lowering sites that spell C++ const on a reference follow the declared
# access of what they bind.
from typing import Any
from tpy import int32, Own, readonly
from part_proto import main as proto_main
from part_borrowed import main as borrowed_main
from part_union_eq import main as union_eq_main
from part_wrapper_arg import main as wrapper_arg_main
from part_ptr_arg import main as ptr_arg_main

type Tree = int32 | list[Tree]
type Json = int32 | dict[str, Json]


class A:
    def __init__(self, x: int32) -> None:
        self.x = x

    def bump(self) -> int32:
        self.x += 1
        return self.x

    @readonly
    def get_x(self) -> int32:
        return self.x


class B:
    def __init__(self, y: int32) -> None:
        self.y = y


class P:
    def __init__(self, x: int32) -> None:
        self.x = x

    def get_x(self) -> int32:
        return self.x


def size(t: Tree) -> int32:
    if isinstance(t, list):
        n = 0
        for c in t:
            n += size(c)
        return n
    return 1


def grow(t: Tree) -> None:
    if isinstance(t, list):
        t.append(3)  # the alias of a written wrapper param is mutable  # tpyc: ok


def put(v: Json) -> None:
    if isinstance(v, dict):
        v["k"] = 1  # a subscript write through it  # tpyc: ok


def from_own(u: Own[A | B]) -> int32:  # tpyc: warning(/never consumed/)
    if isinstance(u, A):
        return u.bump()  # an Own union param's alias is mutable  # tpyc: ok
    return 0


def any_and(a: Any) -> int32:
    if isinstance(a, A) and a.get_x() > 0:  # the condition's cast reads `a`  # tpyc: ok
        return 1
    return 0


def narrowing() -> None:
    t: Tree = [1, 2]
    grow(t)
    print("narrow wrapper", size(t))
    j: Json = {"a": 2}
    put(j)
    if isinstance(j, dict):
        print("narrow setitem", len(j))
    a = A(5)
    print("narrow own", from_own(A(6)), from_own(B(1)), a.x)
    print("narrow any", any_and(A(1)), any_and(A(0)))


def bump_p(p: A) -> int32:
    return p.bump()


def comprehension() -> None:
    # the literal's records are the comprehension's own (fresh), written there
    print("comp read", [p.get_x() for p in [P(7), P(8)]])  # tpyc: ok
    print("comp write", [bump_p(a) for a in [A(1), A(2)]])  # tpyc: ok
    xs = [A(10), A(20)]
    print("comp lvalue", [bump_p(a) for a in xs], xs[0].x, xs[1].x)


def main() -> None:
    narrowing()
    comprehension()
    proto_main()
    borrowed_main()
    union_eq_main()
    wrapper_arg_main()
    ptr_arg_main()


main()
