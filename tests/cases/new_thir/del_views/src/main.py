# What an end changes is changed for the rest of the program: a text, a number or an object that was
# read before keeps what it was, wherever the object ends. `Quiet`, without a `__del__`: nothing is kept.
from tpy import *


G = "the first text, long enough for the heap"
big: int = 10 ** 30
count = 1


class Changes:
    n: int32
    t: str

    def __init__(self, n: int32) -> None:
        self.n = n
        self.t = "of its own, long enough for the heap"

    def __del__(self) -> None:
        global G, big, count
        # In front, where whoever still looked at the old text would see it.
        G = "+" + G
        big = big * 3
        count = count + self.n


class Holder:
    c: Changes

    def __init__(self, c: Own[Changes]) -> None:
        self.c = c


class Quiet:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def start() -> None:
    global G, big, count
    G = "the first text, long enough for the heap"
    big = 10 ** 30
    count = 1


def show(at: str, s: str, b: int, n: int32) -> None:
    print(at, s)
    print(at, b)
    print(at, n)


def statement() -> None:
    s = G
    b = big
    # Ends with its statement: `s` and `b` are copies.
    Changes(1)
    show("statement", s, b, count)


def quiet() -> None:
    s = G
    b = big
    # Ends nothing: `s` is a view.
    Quiet(1)
    show("quiet", s, b, count)


def makes() -> None:
    c = Changes(5)
    c.n += 1


def takes(s: str, h: Own[Holder]) -> None:
    # `s` was read before, and the object ends here.
    h.c = Changes(2)
    print("takes", s)


def puts(h: Holder, c: Own[Changes]) -> None:
    s = G
    # The one that was there ends. The new one was made by the caller.
    h.c = c
    print("puts", s)


def replaced() -> None:
    h = Holder(Changes(1))
    puts(h, Changes(2))
    print("replaced", count)


def callee() -> None:
    s = G
    makes()
    print("callee", s)
    takes(G, Holder(Changes(1)))
    print("callee", count)


def rounds() -> None:
    s = G
    for i in range(2):
        # Ends in each round, before or after the next one is made.
        c = Changes(i)
        c.n += 1
    print("round", s)


def number() -> int32:
    c = Changes(3)
    return c.n


def operands() -> None:
    # Read from left to right: the first before the end, the last after it.
    print("operands", count * 100 + number() * 10 + count)


def returned() -> int32:
    # `count` is read before the object in `number` ends.
    return count * 10 + number()


# A `__del__` that makes an object of its own class.
class Again:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __del__(self) -> None:
        global G
        G = "-" + G
        again(self.n)


# Only the ends in it change `G`, and they come back here.
def again(n: int32) -> None:
    if n > 0:
        a = Again(n - 1)
        print("again", a.n)


def recursive() -> None:
    s = G
    again(2)
    print("recursive", s)
    print("recursive", G)
    t = G
    # The same where the first one ends here.
    Again(1)
    print("recursive", t)


def renamed(c: bool) -> None:
    s = G
    a = Changes(1)
    b = a
    # `b` keeps the old object, so this ends nothing yet.
    a = Changes(20)
    print("renamed", count)
    b.n = 50
    if c:
        b = a
    b.n += 5
    print("renamed", b.n)
    print("renamed", a.n)
    for i in range(2):
        # The second round ends the object of the first.
        a = Changes(i)
    print("renamed", s)


def main() -> None:
    statement()
    start()
    quiet()
    callee()
    start()
    replaced()
    start()
    rounds()
    print("round", G)
    start()
    operands()
    start()
    print("returned", returned())
    print("returned", count)
    start()
    recursive()
    start()
    renamed(True)
    print("renamed", count)
    start()
    renamed(False)
    print("renamed", count)


main()
