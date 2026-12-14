# A method declared to write its receiver (`@readonly(False)`, a `@dynamic` override)
# counts as writing it whatever its body does; a readonly borrow of it writes nothing.
from typing import Iterator, Protocol
from tpy import dynamic, readonly


@dynamic
class Pinger(Protocol):
    def ping(self) -> int: ...


class Dog:
    items: list[int]

    def __init__(self) -> None:
        self.items = [1, 2, 3]


class Cat:
    age: int

    def __init__(self, age: int) -> None:
        self.age = age


class Holder(Pinger):
    pet: Dog | Cat
    xs: list[int]

    def __init__(self) -> None:
        self.pet = Dog()
        self.xs = [5]

    def size(self) -> int:
        return len(self.xs)

    @readonly(False)
    def count(self) -> int:
        return len(self.xs)

    def ping(self) -> int:
        return len(self.xs)

    def ro(self) -> readonly[list[int]]:
        return self.xs

    def rw(self) -> list[int]:
        return self.xs


def match_withheld(h: Holder) -> None:
    match h.pet:
        case Dog(items=lst):
            # The declaration says `count` may write `h`.
            n = h.count()  # tpyc: warning(/'h.pet' may be mutated by 'count\(\)'/)
            print("match_withheld:", len(lst), n)
        case Cat(age=a):
            print("match_withheld: cat", a)


def match_dynamic(h: Holder) -> None:
    match h.pet:
        case Dog(items=lst):
            # A `@dynamic` override may be replaced by one that writes `h`.
            n = h.ping()  # tpyc: warning(/'h.pet' may be mutated by 'ping\(\)'/)
            print("match_dynamic:", len(lst), n)
        case Cat(age=a):
            print("match_dynamic: cat", a)


def match_plain(h: Holder) -> None:
    match h.pet:
        case Dog(items=lst):
            # `size` writes nothing of `h`: no warning.
            n = h.size()  # tpyc: ok
            print("match_plain:", len(lst), n)
        case Cat(age=a):
            print("match_plain: cat", a)


def match_readonly_borrow(h: Holder) -> None:
    match h.pet:
        case Dog(items=lst):
            # A readonly borrow of `h.xs` grants the caller no write of `h`.
            n = len(h.ro())  # tpyc: ok
            print("match_readonly_borrow:", len(lst), n)
        case Cat(age=a):
            print("match_readonly_borrow: cat", a)


def match_writable_borrow(h: Holder) -> None:
    match h.pet:
        case Dog(items=lst):
            # A writable borrow of `h.xs` lets the caller write `h`.
            n = len(h.rw())  # tpyc: warning(/'h.pet' may be mutated by 'rw\(\)'/)
            print("match_writable_borrow:", len(lst), n)
        case Cat(age=a):
            print("match_writable_borrow: cat", a)


def walk(xs: list[int]) -> Iterator[int]:
    for x in xs:
        yield x


def look_ro(h: Holder) -> int:
    return len(h.ro())


def frame_readonly_borrow(h: Holder) -> Iterator[int]:
    for i in range(2):
        # `look_ro` only takes a readonly borrow of `h.xs`: it writes nothing of `h`.
        it = walk(h.xs)  # tpyc: ok
        print("frame_readonly_borrow:", look_ro(h), next(it, -1))
        yield i


def main() -> None:
    match_withheld(Holder())
    match_dynamic(Holder())
    match_plain(Holder())
    match_readonly_borrow(Holder())
    match_writable_borrow(Holder())
    for x in frame_readonly_borrow(Holder()):
        print("frame_readonly_borrow: pass", x)


main()
