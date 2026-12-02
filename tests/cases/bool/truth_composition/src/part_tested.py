# The value an `or` / `and` yields tested again (`bool(x or y)`): the test
# jumps on each operand, as `if` does, at every position. CPython tests the
# chosen operand again there (a documented difference), so the bool-form
# lines print results only; each `if`-form twin prints its calls, which
# CPython makes once too.
from typing import Callable
from tpy import Own, Ptr, take_ptr, int32

calls: list[str] = []


class A:
    def __init__(self, tag: str, v: bool) -> None:
        self.tag = tag
        self.v = v

    def __bool__(self) -> bool:
        calls.append(self.tag)
        return self.v


def mk(tag: str, v: bool) -> Own[A]:
    return A(tag, v)


def took() -> str:
    got = " ".join(calls)
    calls.clear()
    return got


class Holder:
    p: "Ptr[Reseat]"
    other: "Ptr[Reseat]"

    def __init__(self) -> None:
        self.p = Ptr[Reseat]()
        self.other = Ptr[Reseat]()


class Reseat:
    def __init__(self, tag: str, h: Ptr[Holder]) -> None:
        self.tag = tag
        self.h = h

    def __bool__(self) -> bool:
        calls.append(self.tag)
        # repoints the field the select read
        self.h.p = self.h.other
        return True


def fresh_left() -> None:
    n = 0
    # while head: the fresh left operand tested once per evaluation
    while bool(mk("w", False) or False):  # tpyc: ok
        n += 1
    calls.clear()
    while mk("w", False) or False:
        n += 1
    print("tested while", n, took())
    # comprehension filter
    picked = [i for i in range(3) if bool(mk("c", i > 1) or False)]  # tpyc: ok
    calls.clear()
    twin = [i for i in range(3) if mk("c", i > 1) or False]
    print("tested comp", picked, twin, took())
    # lambda body
    f: Callable[[bool], bool] = lambda v: bool(mk("l", v) or False)  # tpyc: ok
    r = f(True)
    calls.clear()
    print("tested lambda", r)


def nested(d: A) -> None:
    # a 4-level nested group jumps on each reached operand
    a = A("a", False)
    b = A("b", True)
    c = A("c", False)
    e = A("e", True)
    r = bool(((((a or b) and c) or d) and e) or False)  # tpyc: ok
    calls.clear()
    if ((((a or b) and c) or d) and e) or False:
        print("tested nested4 body")
    print("tested nested4", r, took())
    r1 = bool((mk("n", True) or False) or d)  # tpyc: ok
    calls.clear()
    if (mk("n", True) or False) or d:
        print("tested nested body")
    print("tested nested", r1, took())
    r2 = bool((a and b) or mk("m", True))
    calls.clear()
    print("tested nested and", r2)


def chain(b: int) -> None:
    a = A("ch", True)
    c = A("cc", True)
    # one source chain
    r = bool(a or c or False)
    calls.clear()
    if a or c or False:
        print("tested chain body")
    print("tested chain", r, took())
    y = A("y", False)
    # a builtin right operand is tested by its own runtime test
    r2 = bool(y or b)  # tpyc: ok
    print("tested scalar", r2, took())


def ptr_field() -> None:
    h = Holder()
    first = Reseat("first", take_ptr(h))
    second = Reseat("second", take_ptr(h))
    h.p = take_ptr(first)
    h.other = take_ptr(second)
    r = bool(h.p or False)  # tpyc: ok
    calls.clear()
    print("tested ptr field", r)


# The `n` of every Seen tested: a value changed through its holder, read
# back from the last test, shows that the holder's own object was tested.
seen: list[int32] = []


class Seen:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __bool__(self) -> bool:
        seen.append(self.n)
        return self.n > 0


class SeenHolder:
    s: Seen | None

    def __init__(self) -> None:
        self.s = Seen(1)

    def test(self) -> bool:
        # an owned Optional field: its payload is the tested object
        return bool(self.s or False)  # tpyc: ok


class Grows:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __bool__(self) -> bool:
        r = self.n == 3
        if len(grown) < 2:
            # reallocates the list the tested element lives in
            for i in range(64):
                grown.append(Grows(i))
        return r


grown: list[Grows] = [Grows(3)]


def first(xs: list[Grows]) -> Grows:
    return xs[0]


def held() -> None:
    h = SeenHolder()
    s = h.s
    if s is not None:
        s.n = 7
    r = h.test()
    print("tested opt field", r, seen[-1])
    xs: list[Seen | None] = [Seen(0)]
    # an Optional list element: the element itself, not a copy
    r2 = bool(xs[0] or False)  # tpyc: ok
    e = xs[0]
    if e is not None:
        e.n = 5
        print("tested opt elem", r2, bool(xs[0] or False), seen[-1])
    # a borrowed call result whose __bool__ reallocates its container
    r3 = bool(first(grown) or False)  # tpyc: ok
    print("tested grown", r3, len(grown))


def main() -> None:
    held()
    fresh_left()
    nested(A("d", True))
    chain(0)
    ptr_field()
