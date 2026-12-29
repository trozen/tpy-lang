# A second name for a text only looks at it, as long as that stays the same. Else it has its own.
from tpy import *


def looks(s: str) -> str:
    a = s
    b = a
    return b


def changed_later(s: str) -> str:
    t = s + "."
    old = t
    # `old` is Python's old text, not the one that `t` gets here.
    t += " more"
    t = t + old
    return old + t


def previous(n: int32) -> str:
    before = "none"
    now = "a text that is long enough"
    for i in range(n):
        before = now
        now += "+"
    return before


def smallest(a: str, b: str, c: str) -> str:
    # Several stores, each of a text that stays.
    found = a
    if b < found:
        found = b
    if c < found:
        found = c
    return found


def out_of_an_arm(s: str, c: bool) -> str:
    found = "nothing that was found"
    if c:
        # Gone at the end of the arm, so `found` needs its own.
        inside = s + " from the arm"
        found = inside
    return found


def out_of_a_loop(s: str) -> str:
    last = ""
    for i in range(3):
        one = s + "."
        last = one
        s = one
    return last


def swapped(a: str, b: str) -> str:
    # Each looks at the other's text for a while.
    c = a
    a = b
    b = c
    return a + "|" + b


def of_a_constant(c: bool) -> str:
    word = "no, and nothing else"
    if c:
        word = "yes, and nothing else"
    return word


def in_each_arm(p: str, n: int32) -> str:
    v = p
    if n == 0:
        return "in the first arm"
    elif n == 1:
        # Of another such name in one arm, of the parameter itself in the next.
        w = v
    else:
        w = p
    return w


def new_in_one_arm(s: str, c: bool) -> str:
    if c:
        t = s + "!"
    else:
        t = s
    return t


def gone(s: str, c: bool) -> str:
    t = s + " that was looked at"
    if c:
        x = t
        print(x)
    # `x` is gone at the end of the arm, so nobody needs `t`.
    return t + "!"


def still_there(s: str) -> str:
    t = s + " that is looked at"
    x = t
    if len(s) < 100:
        # `x` lives around this arm, so `t` is copied.
        u = t + "!"
        print(u)
    return x


def second_names():
    print(looks("looked at by two names"))
    print(changed_later("the text before the change"))
    print(previous(0))
    print(previous(3))
    print(smallest("the b of them all", "the a of them all", "the c of them all"))
    print(out_of_an_arm("a text", True))
    print(out_of_an_arm("a text", False))
    print(out_of_a_loop("a text that grows by dots"))
    print(swapped("the first of the two", "the second of the two"))
    print(of_a_constant(True))
    print(of_a_constant(False))
    print(in_each_arm("a text for the arms", 0))
    print(in_each_arm("a text for the arms", 1))
    print(in_each_arm("a text for the arms", 2))
    print(new_in_one_arm("a text made longer", True))
    print(new_in_one_arm("a text as it is", False))
    print(gone("a text of some length", True))
    print(gone("a text of some length", False))
    print(still_there("a text of some length"))
