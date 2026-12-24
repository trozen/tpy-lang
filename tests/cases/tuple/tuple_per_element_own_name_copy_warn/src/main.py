# An Own[T] source NOT at last use (ob is read again after), passed by NAME into
# a per-element-Own slot, COPIES into owned storage. This is warned (matching the
# scalar T->Own[T] copy) rather than the raw C++ error it used to produce. The
# copy is intended: ob stays usable after the call. (The param is const, so the
# copy can't be observed via callee mutation; read-only.)
from tpy import int32, Own, readonly


class Box:
    val: int32

    def __init__(self, v: int32) -> None:
        self.val = v


def sink(p: tuple[Own[Box], int32]) -> int32:  # tpyc: warning(/owned tuple param 'p' is never consumed/)
    return p[0].val + p[1]


def f(ob: Own[Box]) -> int32:  # tpyc: warning(/Own\[Box\] param 'ob' is never consumed/)
    pair = (ob, 0)
    r = sink(pair)  # tpyc: warning(/copies Box into owned storage \(tuple element 0\)/)
    return r + ob.val


# A captured tuple returned at a wider per-element slot: the number at a union
# that could hold a Box is no copy of an object, so only element 1 is warned.
def captured(box: Box) -> int32:
    pair: tuple[int32, Box] = (1, box)

    def inner() -> tuple[Own[int32 | Box], Own[Box]]:
        return pair  # tpyc: warning(/copies Box into owned storage \(tuple element 1\)/)

    _n, b = inner()
    return b.val


def frozen() -> tuple[Own[readonly[Box]], int32]:
    return Box(9), 2


# A tuple with a readonly element, read again after the call: the whole tuple is
# copied once and warned once, naming the element as declared.
def readonly_element() -> int32:
    pair = frozen()
    r = sink(pair)  # tpyc: warning(/copies tuple\[Own\[readonly\[Box\]\], int32\] into owned storage/)
    return r + pair[0].val


def main() -> None:
    print(f(Box(5)))
    print("captured", captured(Box(7)))
    print("readonly", readonly_element())


main()
