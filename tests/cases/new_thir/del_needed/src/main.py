# What a `__del__` reads is needed until its object ends, so it is copied where it would be moved
# otherwise. `Plain` is the same class without one: its texts are moved.
from tpy import *
from part_numbers import numbers
from part_objects import objects


KEPT = ""
SEEN = ""


class Text:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


class Ends:
    t: Text
    own: str
    unread: str

    def __init__(self, s: str) -> None:
        self.t = Text(s + ", long enough for the heap")
        self.own = s + " own, long enough for the heap"
        self.unread = s + " unread, long enough for the heap"

    def __del__(self) -> None:
        print("end", self.t.name)
        print("end", self.own)


class Plain:
    t: Text
    own: str

    def __init__(self, s: str) -> None:
        self.t = Text(s + ", long enough for the heap")
        self.own = s + " own, long enough for the heap"


# A `__del__` that reads nothing.
class Silent:
    own: str

    def __init__(self, s: str) -> None:
        self.own = s + " own, long enough for the heap"

    def __del__(self) -> None:
        print("end", "silent")


def last() -> None:
    global KEPT
    e = Ends("last")
    # Both are read at the end. A text in an object in it, too.
    KEPT = e.own
    print("last", KEPT)
    KEPT = e.t.name
    print("last", KEPT)
    # Nobody reads this one again: moved.
    KEPT = e.unread
    print("last", KEPT)


def plain() -> None:
    global KEPT
    p = Plain("plain")
    # Nobody needs them afterwards: both moved.
    KEPT = p.own
    print("plain", KEPT)
    KEPT = p.t.name
    print("plain", KEPT)


def replaced() -> None:
    global KEPT
    e = Ends("replaced")
    # The end reads what it has by then: moved.
    KEPT = e.own
    e.own = "new"
    print("replaced", KEPT)


def rounds() -> None:
    global KEPT
    for i in range(3):
        e = Ends("round")
        KEPT = e.own
        if i == 1:
            # It ends here with the text it had.
            continue
        e.own = "late"


def returned() -> str:
    e = Ends("returned")
    # The object ends after this is read, but needs it then.
    return e.own


def without_a_name() -> str:
    # The object is gone with the statement, and its end still has the text.
    return Ends("no name").own


def part_without_a_name() -> str:
    return Ends("no name").t.name


def plain_without_a_name() -> str:
    # Moved out of the object.
    return Plain("no name").own


def writes(n: int32) -> int32:
    global KEPT
    KEPT = "changed"
    return n


def both(a: str, n: int32) -> None:
    global SEEN
    SEEN = a


def saved() -> None:
    # The text waits for the second argument, which writes: a copy, or taken out of the object where
    # no end reads it.
    both(Ends("saved").own, writes(1))
    print("saved", SEEN)
    both(Silent("silent").own, writes(1))
    print("saved", SEEN)
    both(Plain("plain").own, writes(1))
    print("saved", SEEN)


def part(t: Text, n: int32) -> None:
    global SEEN
    SEEN = t.name


def saved_part() -> None:
    # The argument is a part of an object without a name, which lives as long.
    part(Ends("saved part").t, writes(1))
    print("saved part", SEEN)


# The end of the outer object reads a text of the one in it, which has no end of its own.
class Outer:
    t: Text

    def __init__(self, s: str) -> None:
        self.t = Text(s + ", long enough for the heap")

    def __del__(self) -> None:
        print("outer", self.t.name)


class Around:
    o: Outer

    def __init__(self, s: str) -> None:
        self.o = Outer(s)


def inner() -> None:
    global KEPT
    a = Around("inner")
    KEPT = a.o.t.name
    print("inner", KEPT)


def main() -> None:
    last()
    plain()
    replaced()
    rounds()
    print("rounds", KEPT)
    r = returned()
    print("returned", r)
    a = without_a_name()
    print("no name", a)
    b = part_without_a_name()
    print("no name", b)
    print("no name", plain_without_a_name())
    saved()
    saved_part()
    inner()
    numbers()
    objects()


main()
