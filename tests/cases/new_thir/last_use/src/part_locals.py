# Stores to a local take over what another one has, where the local needs a value of its own.
from tpy import *


def to_locals(a: str) -> str:
    one = a + ", in a local"
    # `two` changes later, so it needs a text of its own: that of `one`.
    two = one
    two += "!"
    three = "short"
    if len(two) > 3:
        three = two
    three += "?"
    return three


def fibonacci(n: int32) -> int:
    a: int = 0
    b: int = 1
    for i in range(n):
        c = a + b
        # The numbers go round, none is copied.
        a = b
        b = c
    return a


def swapped(a: str, b: str) -> str:
    x = a + "."
    y = b + "."
    # Each of the three is the last use before the next store.
    z = x
    x = y
    y = z
    return x + " " + y


def longest(a: str, n: int32) -> str:
    best = ""
    for i in range(n):
        line = a
        for k in range((i * 2) % 5):
            line += "-"
        if len(line) > len(best):
            # The next round has a new `line`.
            best = line
    return best


def previous(b: bytes) -> bytes:
    last = b""
    for i in range(3):
        data = b + b", in each round"
        # `data` ends with the round, so `last` needs bytes of its own: these.
        last = data
    return last


def looked_at_before(a: str) -> str:
    one = a + ", looked at"
    v = one
    print(v)
    # `v` is still there, but nothing reads it any more.
    two = one
    two += "!"
    return two


def looked_at_later(a: str) -> str:
    one = a + ", the first"
    two = one
    two += "!"
    one = a + ", the second"
    # It looks at the text that `one` has now, not at the one that went to `two`.
    v = one
    print(v)
    return two


def locals_():
    print("locals")
    print(to_locals("a text"))
    print(fibonacci(200))
    print(swapped("the first of the two", "the second of the two"))
    print(longest("a line of some length", 6))
    print(previous(b"some bytes"))
    print(looked_at_before("a text"))
    print(looked_at_later("a text"))
