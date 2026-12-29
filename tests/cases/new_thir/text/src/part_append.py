# `+` whose left text may become the result: where nobody needs it any more, and where somebody does.
from tpy import *


def grows(n: int32) -> str:
    t = ""
    for i in range(n):
        # Longer in place: nothing reads the old text again.
        t += "ab"
    return t


def written_out(a: str) -> str:
    t = a + "-"
    t = t + a
    t = t + a + "/" + a
    return t


def read_later(a: str) -> str:
    t = a + " and more"
    # `t` is read below, so this copies it.
    u = t + "!"
    return t + u


def with_itself(a: str) -> str:
    t = a + "."
    # The text on the right is the one on the left.
    t = t + t
    t += t
    return t


def end_of(s: str) -> str:
    return s + ", at the end"


def with_a_new_one(a: str) -> str:
    t = a + "."
    # The call is done before `+` runs, and gave a text of its own.
    t += end_of(t)
    return t


def two(a: str, b: str) -> str:
    return a + "|" + b


def beside(a: str) -> str:
    t = a + " beside itself"
    # The other argument still looks at `t` when `+` runs.
    return two(t, t + "!")


def compared_with_longer(a: str, more: str) -> bool:
    t = a + " compared"
    # The left side still needs `t`: without it, it would be less than any other.
    return t < t + more


def compared_inside(a: str) -> bool:
    t = a + " compared"
    # The chain needs a step, and stands inside another chain, which needs one, too.
    # Here it is a part of the argument of `print`.
    print(False == ("a" < t + "b" < "z") == True)
    return False == ("a" < t + "b" < "z") == True


def in_a_loop(a: str):
    t = a + "."
    for i in range(3):
        # Each round reads what the last one had.
        print(t + "?")
    for i in range(3):
        u = t + "#"
        t = u + "$"
    print(t)


def in_an_arm(a: str, c: bool) -> str:
    t = a + "."
    if c:
        u = t + "taken"
        t = "new"
        return u + t
    u = t + "copied"
    return u + t


def of_a_parameter(s: str) -> str:
    # Its own, as it is stored to.
    s = s + "1"
    s += "2"
    return s + "3"


def append():
    t = grows(1000)
    print(len(t))
    print(grows(10))
    print(written_out("a text for each"))
    print(read_later("some text"))
    print(with_itself("twice and twice again"))
    print(with_a_new_one("the beginning of it"))
    print(beside("a text"))
    print(compared_with_longer("a text that is", "!"))
    print(compared_with_longer("a text that is", ""))
    print(compared_inside("a text"))
    in_a_loop("again and again")
    print(in_an_arm("the text of an arm", True))
    print(in_an_arm("the text of an arm", False))
    print(of_a_parameter("the numbers behind "))
    # An inner `+` gives a new text, which the outer one makes longer.
    print("one, " + "two, " + ("three, " + "four") + ".")
