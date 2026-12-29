# `+` whose left operand may become the result: where nobody needs it any more, and where somebody does.
from tpy import *


def grows(n: int32) -> bytes:
    t = b""
    for i in range(n):
        # Longer in place: nothing reads the old value again.
        t += b"ab"
    return t


def written_out(a: bytes) -> bytes:
    t = a + b"-"
    t = t + a
    t = t + a + b"/" + a
    return t


def read_later(a: bytes) -> bytes:
    t = a + b" and more"
    # `t` is read below, so this copies it.
    u = t + b"!"
    return t + u


def with_itself(a: bytes) -> bytes:
    t = a + b"."
    # The value on the right is the one on the left.
    t = t + t
    t += t
    return t


def end_of(s: bytes) -> bytes:
    return s + b", at the end"


def with_a_new_one(a: bytes) -> bytes:
    t = a + b"."
    # The call is done before `+` runs, and gave a value of its own.
    t += end_of(t)
    return t


def two(a: bytes, b: bytes) -> bytes:
    return a + b"|" + b


def beside(a: bytes) -> bytes:
    t = a + b" beside itself"
    # The other argument still looks at `t` when `+` runs.
    return two(t, t + b"!")


def compared_with_longer(a: bytes, more: bytes) -> bool:
    t = a + b" compared"
    # The left side still needs `t`: without it, it would be less than any other.
    return t < t + more


def in_a_loop(a: bytes):
    t = a + b"."
    for i in range(3):
        # Each round reads what the last one had.
        print(t + b"?")
    for i in range(3):
        u = t + b"#"
        t = u + b"$"
    print(t)


def in_an_arm(a: bytes, c: bool) -> bytes:
    t = a + b"."
    if c:
        u = t + b"taken"
        t = b"new"
        return u + t
    u = t + b"copied"
    return u + t


def of_a_parameter(s: bytes) -> bytes:
    # Its own, as it is stored to.
    s = s + b"1"
    s += b"2"
    return s + b"3"


def append():
    t = grows(1000)
    print(len(t))
    print(grows(10))
    print(written_out(b"a text for each"))
    print(read_later(b"some text"))
    print(with_itself(b"twice and twice again"))
    print(with_a_new_one(b"the beginning of it"))
    print(beside(b"a text"))
    print(compared_with_longer(b"a text that is", b"!"))
    print(compared_with_longer(b"a text that is", b""))
    in_a_loop(b"again and again")
    print(in_an_arm(b"the text of an arm", True))
    print(in_an_arm(b"the text of an arm", False))
    print(of_a_parameter(b"the numbers behind "))
    # An inner `+` gives a new value, which the outer one makes longer.
    print(b"one, " + b"two, " + (b"three, " + b"four") + b".")
