# What has to stay a copy, as somebody still needs the text, the bytes or the number. A wrong move
# would print something else, but where a section says that only the C++ shows it. Beside these:
# `gone_again` needs no copy, and in `only_looks` no variable has a text of its own to give.
from tpy import *


class Doc:
    text: str

    def __init__(self, text: str) -> None:
        self.text = text


class Pair:
    first: str
    second: str

    def __init__(self, a: str) -> None:
        x = a + ", built"
        # The second field needs the text, too.
        self.first = x
        self.second = x


def pick(d: Doc, s: str) -> Doc:
    print(s)
    return d


def read_later(d: Doc, a: str) -> None:
    t = a + ", read later"
    d.text = t
    print(t)


def on_one_way(d: Doc, a: str, c: bool) -> None:
    t = a + ", on one way"
    d.text = t
    if c:
        t = "another text of that length"
    print(t)


def in_the_next_round(d: Doc, a: str) -> None:
    t = a + ", in the next round"
    for i in range(3):
        d.text = t
        print(d.text)


def not_filled_again(d: Doc, a: str) -> None:
    t = a + ", the first"
    for i in range(3):
        # The first round goes on without a new text.
        d.text = t
        print(d.text)
        if i == 0:
            continue
        t = a + ", a later one"


def before_it_in_the_next_round(b: bytes) -> bytes:
    t = b + b", in the next round"
    last = b""
    for i in range(2):
        print(t)
        last = t
        last += b"!"
    return last


def another_looks_at_it(d: Doc, a: str) -> None:
    t = a + ", looked at"
    v = t
    d.text = t
    # `v` would look at the memory that the field has now.
    d.text = "x"
    print(v)


def another_looks_at_that_one(d: Doc, a: str) -> None:
    t = a + ", looked at"
    v = t
    w = v
    d.text = t
    d.text = "x"
    print(w)


def in_an_arm(d: Doc, a: str) -> None:
    # Short enough to be inside the variable, where `w` looks at it.
    t = a + ", looked at"
    if len(a) > 0:
        w = t
        d.text = t
        print(w)


def gone_again(d: Doc, a: str) -> None:
    t = a + ", looked at before"
    if len(a) > 1:
        w = t
        print(w)
    # `w` is gone: this is no copy.
    d.text = t


def only_looks(d: Doc, a: str) -> str:
    # Both look at the text of the caller, so the field gets a copy each time.
    t = a
    d.text = t
    d.text = a
    return a


def itself(a: str) -> str:
    t = a + ", itself"
    t = t
    return t


def in_the_same_statement(d: Doc, a: str) -> None:
    t = a + ", in one statement"
    # What finds the place reads `t` after the value is worked out. This copy is only careful: C++
    # takes the text after that call, so no output shows a move, only the C++ does.
    pick(d, t).text = t


def number(n: int) -> int:
    k = n * n
    m = k
    m += 1
    return m - k


def kept():
    print("kept")
    d = Doc("empty")
    read_later(d, "a text")
    print(d.text)
    on_one_way(d, "a text", False)
    on_one_way(d, "a text", True)
    print(d.text)
    in_the_next_round(d, "a text")
    not_filled_again(d, "a text")
    print(before_it_in_the_next_round(b"some bytes"))
    another_looks_at_it(d, "a text")
    print(d.text)
    another_looks_at_that_one(d, "a text")
    in_an_arm(d, "a")
    print(d.text)
    gone_again(d, "a text")
    print(d.text)
    print(only_looks(d, "a text that is only looked at"))
    print(d.text)
    print(itself("a text"))
    in_the_same_statement(d, "a text")
    print(d.text)
    p = Pair("a text")
    print(p.first)
    print(p.second)
    print(number(10 ** 20))
