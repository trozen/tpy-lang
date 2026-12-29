# The other spellings of the owned Optional type and the other places the
# matched name can live.
from tpy import Own, int32

from fixtures import A, Box2, find, find_box, find_optional, find_readonly


def optional_spelling(k: int32) -> None:
    m = find_optional(k)
    match m:
        case A() as x:  # tpyc: ok
            x.n += 1
            print("optional_spelling", m.n)
        case _:
            print("optional_spelling other")


# a readonly object is read through the local, a capture and an `as` name
def readonly_payload(k: int32) -> None:
    m = find_readonly(k)
    match m:
        case A(n=1):  # tpyc: ok
            print("readonly_payload one", m.n)
        case A(inn=i) as x:  # tpyc: ok
            print("readonly_payload", m.n, x.n, i.v)
        case None:
            print("readonly_payload none")


def parameter(m: Own[A] | None) -> None:
    match m:
        case A() as x:  # tpyc: ok
            x.n = 80
            print("parameter", m.n)
        case None:
            print("parameter none")


# a generic class inside the owned Optional
def generic_payload(b: Own[Box2[int32]] | None) -> None:
    match b:
        case Box2(k=4) as x:  # tpyc: ok
            x.k = 40
            print("generic_payload", b.k, b.v)
        case Box2(k=j):
            print("generic_payload rest", j)
        case None:
            print("generic_payload none")


# the generic function takes the arms its concrete twin above takes
def generic_function[T](b: Own[Box2[T]] | None) -> int32:
    match b:
        case Box2(k=4) as x:  # tpyc: ok
            x.k = 40
            return b.k
        case Box2(k=j):
            return j
        case None:
            return -1


def loop() -> None:
    k = 0
    while k < 5:
        m = find(k)
        k += 1
        match m:
            case A(n=1):  # tpyc: ok
                continue
            case A(n=3):  # tpyc: ok
                print("loop stop")
                break
            case A() as x:  # tpyc: ok
                x.n += 5
                print("loop", m.n)
            case None:
                print("loop none")


class Finder:
    base: int32

    def __init__(self, base: int32) -> None:
        self.base = base

    def show(self, k: int32) -> None:
        m = find(self.base + k)
        match m:
            case A(n=v):  # tpyc: ok
                print("method", v, m.n)
            case _:
                print("method other")


# the nested def reads the object the arm bound
def closure(k: int32) -> None:
    m = find(k)
    match m:
        case A() as x:  # tpyc: ok
            def read() -> int32:
                return x.n
            m.bump()
            print("closure", read())
        case None:
            print("closure none")


def main() -> None:
    for k in [0, 1, 2]:
        optional_spelling(k)
        readonly_payload(k)
        parameter(find(k))
        Finder(-1).show(k)
        closure(k)
    for k in [0, 3, 4]:
        generic_payload(find_box(k))
        print("generic_function", generic_function(find_box(k)))
    loop()
