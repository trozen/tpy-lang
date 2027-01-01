# Objects without a value for a field: what is read of one before it is set, which under CPython is
# an AttributeError.
from tpy import *


class Loud:
    n: int32
    s: str

    def __init__(self, n: int32 = 5) -> None:
        print("Loud", n)
        self.n = n
        self.s = "loud"


class Sometimes:
    # One way through `__init__` leaves it unset.
    loud: Loud

    def __init__(self, yes: bool) -> None:
        if yes:  # tpyc: warning(/until it is set it holds a default value/)
            self.loud = Loud(3)


class Holder:
    loud: Loud


class Begun:
    # What a new one starts with before `__init__` runs.
    k: int32 = 3
    name: str = "begun"
    n: int32

    def __init__(self) -> None:
        self.n = 1


class Perhaps:
    begun: Begun

    def __init__(self, yes: bool) -> None:
        if yes:  # tpyc: warning(/until it is set it holds a default value/)
            self.begun = Begun()


class Inside:
    loud: Loud

    def __init__(self) -> None:
        self.loud = Loud(7)


class Outside:
    inner: Inside

    def __init__(self, yes: bool) -> None:
        if yes:  # tpyc: warning(/until it is set it holds a default value/)
            self.inner = Inside()


class Bare:
    # Without an `__init__` and without defaults.
    n: int32
    share: float
    is_on: bool
    name: str


def unset() -> None:
    a = Sometimes(True)
    print("set", a.loud.n)
    # No `__init__` runs for the field: it is an empty object, which CPython does not have.
    b = Sometimes(False)
    print("unset", b.loud.n)
    print("unset", len(b.loud.s))
    b.loud.n += 1
    print("unset", b.loud.n)
    # Inside of an unset object, too: an object that is read, then stored.
    o = Outside(False)
    print("unset", o.inner.loud.n)
    o.inner.loud = Loud(9)
    o.inner.loud.n += 1
    print("set", o.inner.loud.n)
    # The defaults of its class are not there either: 0 and an empty text.
    c = Perhaps(False)
    print("unset", c.begun.k)
    print("unset", len(c.begun.name))
    print("set", Perhaps(True).begun.k)
    # Without an `__init__` of the class around it, that of the field runs. No warning says so
    # (BUGS.md#annotation-only-class-field-default-init).
    h = Holder()
    h.loud.n += 1
    print("made", h.loud.n)


def bare() -> None:
    # Under CPython the fields are not there until they are set. Nothing warns
    # (BUGS.md#annotation-only-class-field-default-init).
    b = Bare()
    print("bare", b.n)
    print("bare", b.share)
    print("bare", b.is_on)
    print("bare", len(b.name))
    b.name += "x"
    print("bare", b.name)


def main() -> None:
    unset()
    bare()
