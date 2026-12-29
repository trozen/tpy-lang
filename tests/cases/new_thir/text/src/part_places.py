# `+` beside a second name of its text, in conditions and bounds, and where nothing gets to.
from tpy import *


def with_a_name_later(n: int32) -> str:
    out = ""
    for i in range(n):
        # Longer in place: `result` is not there yet, though it looks at `out`.
        out += "0123456789"
    result = out
    return result


def named_in_each_round(n: int32):
    t = "each round"
    for i in range(n):
        # The name of the last round is gone.
        t = t + "-" + "+"
        seen = t
        print(seen)


def named_before(s: str) -> str:
    s += "!"
    now = s
    # A copy: `now` is read below.
    u = s + " and more"
    print(now)
    return u


def of_views(s: str) -> str:
    t = s + "."
    if len(t) < 30:
        # Two names, one behind the other, that both look at `t`.
        a = t
        b = a
        print(b + a)
    t += " more"
    return t


def in_conditions(s: str) -> str:
    t = s + "."
    # Each `+` copies: the next round reads `t` again.
    while t + "x" < "b" and len(t + "yz") < 12:
        t += "."
    if t + "!" == "a.........!" or "" + t == "b.":
        t += "?"
    elif t + "" < "cz":
        t = "below cz"
    return t


def in_a_bound(s: str) -> int32:
    t = s + "."
    # Worked out once, before the rounds.
    for i in range(len(t + "ab"), len(t) + len(t + "abcd")):
        t += "c"
    return len(t)


def behind_and(a: str, c: bool) -> bool:
    t = a + "."
    # The right side runs only sometimes, and nothing reads `t` after it.
    return c and t + "x" == "a text.x"


def nothing_gets_here(s: str) -> str:
    t = s + "."
    return t
    t = t + "x"
    return t


def of_a_constant() -> str:
    x = "a constant, longer than fifteen"
    return x + ", and more"


def inside_itself(s: str) -> str:
    t = s + "."
    # The inner one is done first, and copies.
    t = t + (t + "!")
    return t


def ends(s: str, end: str = "a\0b") -> str:
    return s + end


def places():
    print(with_a_name_later(4))
    named_in_each_round(3)
    print(named_before("a text with a name"))
    print(of_views("a text of three names"))
    print(in_conditions("a"))
    print(in_conditions("b"))
    print(in_conditions("c"))
    print(in_conditions("d"))
    print(in_a_bound("bound"))
    print(behind_and("a text", True))
    print(behind_and("a text", False))
    print(nothing_gets_here("a text that is given back"))
    print(of_a_constant())
    print(inside_itself("a text inside itself"))
    print(len(ends("the default")))
    print(ends("the default") == "the default" + "a\0b")
