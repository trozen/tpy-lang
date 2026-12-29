# A second name for a value only looks at it, as long as that stays the same. Else it has its own.
from tpy import *


def looks(s: bytes) -> bytes:
    a = s
    b = a
    return b


def changed_later(s: bytes) -> bytes:
    t = s + b"."
    old = t
    # `old` is Python's old value, not the one that `t` gets here.
    t += b" more"
    t = t + old
    return old + t


def previous(n: int32) -> bytes:
    before = b"none"
    now = b"a text that is long enough"
    for i in range(n):
        before = now
        now += b"+"
    return before


def smallest(a: bytes, b: bytes, c: bytes) -> bytes:
    # Several stores, each of a value that stays.
    found = a
    if b < found:
        found = b
    if c < found:
        found = c
    return found


def out_of_an_arm(s: bytes, c: bool) -> bytes:
    found = b"nothing that was found"
    if c:
        # Gone at the end of the arm, so `found` needs its own.
        inside = s + b" from the arm"
        found = inside
    return found


def out_of_a_loop(s: bytes) -> bytes:
    last = b""
    for i in range(3):
        one = s + b"."
        last = one
        s = one
    return last


def swapped(a: bytes, b: bytes) -> bytes:
    # Each looks at the other's value for a while.
    c = a
    a = b
    b = c
    return a + b"|" + b


def of_a_constant(c: bool) -> bytes:
    word = b"no, and nothing else"
    if c:
        word = b"yes, and nothing else"
    return word


def in_each_arm(p: bytes, n: int32) -> bytes:
    v = p
    if n == 0:
        return b"in the first arm"
    elif n == 1:
        # Of another such name in one arm, of the parameter itself in the next.
        w = v
    else:
        w = p
    return w


def new_in_one_arm(s: bytes, c: bool) -> bytes:
    if c:
        t = s + b"!"
    else:
        t = s
    return t


def second_names():
    print(looks(b"looked at by two names"))
    print(changed_later(b"the text before the change"))
    print(previous(0))
    print(previous(3))
    print(smallest(b"the b of them all", b"the a of them all", b"the c of them all"))
    print(out_of_an_arm(b"a text", True))
    print(out_of_an_arm(b"a text", False))
    print(out_of_a_loop(b"a text that grows by dots"))
    print(swapped(b"the first of the two", b"the second of the two"))
    print(of_a_constant(True))
    print(of_a_constant(False))
    print(in_each_arm(b"a text for the arms", 0))
    print(in_each_arm(b"a text for the arms", 1))
    print(in_each_arm(b"a text for the arms", 2))
    print(new_in_one_arm(b"a text made longer", True))
    print(new_in_one_arm(b"a text as it is", False))
