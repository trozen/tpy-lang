# Texts that grow in a macro and beside one, as they do in a function.
from tpy import *
from bm import ended, grow, longer_twice, pair, show


def in_the_macro(s: str) -> str:
    # Its variable is handed over to `+=`, as nobody needs the shorter text.
    return ended(s)


def ended_by_hand(s: str) -> str:
    v = s + "!"
    v += "?"
    return v


def of_the_caller(s: str):
    t = s + ", long enough"
    grow(t, 2)
    # The macro worked on a text of its own.
    print(t)


def as_written(s: str):
    t = s + ", long enough"
    # The macro reads `t` itself: the last read hands it over.
    longer_twice(t)


def after_a_look(s: str) -> str:
    t = s + ", long enough"
    show(t)
    # The variable of the macro that looked at `t` is gone, so `t` is handed over.
    return t + "."


def beside_a_look(s: str):
    t = s + ", long enough to have memory of its own"
    # The macro still looks at `t` when `+` runs, so `t` is copied.
    pair(t, t + "!")


def of_bytes(s: bytes) -> bytes:
    t = s + b", long enough"
    show(t)
    return t + b"."


def after_looks_in_a_loop(s: str, n: int32) -> str:
    t = s + ":"
    for i in range(n):
        u = t + "-"
        show(u)
        # Of each round.
        t = u + "+"
    return t


def between_calls(s: str):
    t = s + "."
    for i in range(3):
        show(t)
        t += "x"
        ended(t)
    show(t)


def texts():
    print("texts")
    print(in_the_macro("a text from outside"))
    print(ended_by_hand("a text from outside"))
    of_the_caller("a text")
    as_written("a text")
    print(after_a_look("a text"))
    beside_a_look("a text")
    print(of_bytes(b"bytes"))
    print(after_looks_in_a_loop("a text of the rounds", 2))
    between_calls("a text of the rounds")
