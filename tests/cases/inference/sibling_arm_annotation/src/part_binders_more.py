# sibling_arm_annotation: binders that store into a sibling arm's declared
# local when no hoist declares it (both arms leave), a loop head over a
# declared parameter, and a `with` target at the declared type.
from typing import Iterator
from tpy import int32


def unpack_tuple(c: bool, pair: tuple[int32, str]) -> float:
    # a non-loop unpack of a tuple value stores into the declared float;
    # both arms return, so nothing is hoisted.
    if c:
        u, tag = pair
        print("unpack_tuple", tag)
        return u / 2
    else:
        u: float = 0.5
        return u / 2


def unpack_tuple_rev(c: bool, pair: tuple[int32, str]) -> float:
    # the same, the annotated arm first.
    if not c:
        u: float = 0.5
        return u / 2
    else:
        u, tag = pair
        print("unpack_tuple_rev", tag)
        return u / 2


def comp_walrus(c: bool) -> float:
    # a comprehension walrus stores into the declared float; nothing hoisted.
    if c:
        ys = [n for n in [1, 2] if (x := n) > 0]
        print("comp_walrus", ys)
        return x / 2
    else:
        x: float = 2.5
        return x / 2


def unpack_head_scalar(c: bool) -> None:
    # an unpack head widens each int32 element into the declared float.
    if c:
        for a, b in [(1, 2), (3, 4)]:
            print("unpack_head_scalar", a / 2, b)
    else:
        a: float = 0.5
    print("unpack_head_scalar", a / 2)


def param_head(x: float) -> None:
    # a loop head over a declared parameter widens each element into it.
    for x in [1, 3]:
        print("param_head", x / 2)


class Gate:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __enter__(self) -> int32:
        return self.n

    def __exit__(self, et: None, ev: None, tb: None) -> None:
        pass


def with_declared(c: bool, g: Gate) -> int32:
    # a with target binds the declared int32 the entered value already is.
    if c:
        with g as x:
            print("with_declared", x)
        return x
    else:
        x: int32 = 1
        return x


def gen_with_declared(c: bool, g: Gate) -> Iterator[int32]:
    # generator: the target writes the frame's declared slot.
    if c:
        with g as x:
            yield x
    else:
        x: int32 = 0
        yield x
    yield x + 1


def main() -> None:
    p = (9, "u")
    for c in [True, False]:
        v = unpack_tuple(c, p)
        print("unpack_tuple", v)
        v = unpack_tuple_rev(c, p)
        print("unpack_tuple_rev", v)
        v = comp_walrus(c)
        print("comp_walrus", v)
    unpack_head_scalar(True)
    unpack_head_scalar(False)
    param_head(0.5)
    g = Gate(7)
    for c in [True, False]:
        n = with_declared(c, g)
        print("with_declared", n)
    print("gen_with_declared", list(gen_with_declared(True, g)),
          list(gen_with_declared(False, g)))
