# `+` beside a second name of its value, in conditions and bounds, and where nothing gets to.
from tpy import *


def with_a_name_later(n: int32) -> bytes:
    out = b""
    for i in range(n):
        # Longer in place: `result` is not there yet, though it looks at `out`.
        out += b"0123456789"
    result = out
    return result


def named_in_each_round(n: int32):
    t = b"each round"
    for i in range(n):
        # The name of the last round is gone.
        t = t + b"-" + b"+"
        seen = t
        print(seen)


def named_before(s: bytes) -> bytes:
    s += b"!"
    now = s
    # A copy: `now` is read below.
    u = s + b" and more"
    print(now)
    return u


def of_views(s: bytes) -> bytes:
    t = s + b"."
    if len(t) < 30:
        # Two names, one behind the other, that both look at `t`.
        a = t
        b = a
        print(b + a)
    t += b" more"
    return t


def in_conditions(s: bytes) -> bytes:
    t = s + b"."
    # Each `+` copies: the next round reads `t` again.
    while t + b"x" < b"b" and len(t + b"yz") < 12:
        t += b"."
    if t + b"!" == b"a.........!" or b"" + t == b"b.":
        t += b"?"
    elif t + b"" < b"cz":
        t = b"below cz"
    return t


def in_a_bound(s: bytes) -> int32:
    t = s + b"."
    # Worked out once, before the rounds.
    for i in range(len(t + b"ab"), len(t) + len(t + b"abcd")):
        t += b"c"
    return len(t)


def behind_and(a: bytes, c: bool) -> bool:
    t = a + b"."
    # The right side runs only sometimes, and nothing reads `t` after it.
    return c and t + b"x" == b"a text.x"


def nothing_gets_here(s: bytes) -> bytes:
    t = s + b"."
    return t
    t = t + b"x"
    return t


def of_a_constant() -> bytes:
    x = b"a constant, longer than fifteen"
    return x + b", and more"


def inside_itself(s: bytes) -> bytes:
    t = s + b"."
    # The inner one is done first, and copies.
    t = t + (t + b"!")
    return t


def ends(s: bytes, end: bytes = b"a\0b") -> bytes:
    return s + end


def places():
    print(with_a_name_later(4))
    named_in_each_round(3)
    print(named_before(b"a text with a name"))
    print(of_views(b"a text of three names"))
    print(in_conditions(b"a"))
    print(in_conditions(b"b"))
    print(in_conditions(b"c"))
    print(in_conditions(b"d"))
    print(in_a_bound(b"bound"))
    print(behind_and(b"a text", True))
    print(behind_and(b"a text", False))
    print(nothing_gets_here(b"a text that is given back"))
    print(of_a_constant())
    print(inside_itself(b"a text inside itself"))
    print(len(ends(b"the default")))
    print(ends(b"the default") == b"the default" + b"a\0b")
