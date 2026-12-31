# Fields of a parameter `Own[..]` stay copies: the caller may have another name for the object, as
# nearly each one here has. A move, or a variable that only looks at the field, would print another text.
from tpy import *
from fixtures import Doc


def stored(d: Doc, s: Own[Doc]) -> None:
    d.text = s.text


def looked_at(d: Doc, s: Own[Doc]) -> str:  # tpyc: warning(/param 's' is never consumed/)
    v = s.text
    d.text = "changed, which is on the heap"
    return v


def by_another_name(d: Doc, s: Own[Doc]) -> str:  # tpyc: warning(/param 's' is never consumed/)
    q = s
    v = q.text
    d.text = "changed, which is on the heap"
    return v


def change(d: Doc) -> int32:
    d.text = "changed, which is on the heap"
    return 1


def by_a_call(d: Doc, s: Own[Doc]) -> str:  # tpyc: warning(/param 's' is never consumed/)
    v = s.text
    change(d)
    return v


def onward(d: Doc, s: Own[Doc]) -> str:
    return looked_at(d, s)


def note(s: str, n: int32) -> None:
    print(s)


def as_an_operand(d: Doc, s: Own[Doc]) -> None:  # tpyc: warning(/param 's' is never consumed/)
    # The text is saved before the other operand changes it.
    note(s.text, change(d))


def one_of_two(d: Doc, s: Own[Doc], c: bool) -> str:  # tpyc: warning(/param 's' is never consumed/)
    q = Doc("a local", b"", 0)
    if c:
        q = s
    v = q.text
    d.text = "changed, which is on the heap"
    return v


def read_after_plus(d: Doc, s: Own[Doc]) -> str:  # tpyc: warning(/param 's' is never consumed/)
    v = s.text + "!"
    d.text = "changed, which is on the heap"
    return v + s.text


class Eater:
    text: str

    def __init__(self, text: str) -> None:
        self.text = text

    def eat(self, s: Own["Eater"]) -> str:  # tpyc: warning(/param 's' is never consumed/)
        v = s.text
        self.text = "changed, which is on the heap"
        return v

    def swallow(self, s: Own["Eater"]) -> None:
        self.text = s.text


def two_names(a: str, k: int32) -> str:
    p = Doc(a, b"", 0)
    z = p
    q = z
    # `z` is given away, and `q` is the same object.
    if k == 0:
        return looked_at(q, z)
    if k == 1:
        return by_another_name(q, z)
    if k == 2:
        return by_a_call(q, z)
    if k == 3:
        return onward(q, z)
    if k == 4:
        return one_of_two(q, z, True)
    if k == 5:
        return read_after_plus(q, z)
    as_an_operand(q, z)
    return "noted"


def read_later(a: str) -> str:
    p = Doc(a + "1", b"", 0)
    z = p
    q = z
    d = Doc("", b"", 0)
    stored(d, z)
    return d.text + q.text


def eaten(a: str) -> str:
    p = Eater(a)
    z = p
    q = z
    return q.eat(z)


def swallowed(a: str) -> str:
    p = Eater(a)
    z = p
    q = z
    q.swallow(z)
    return q.text


def said(s: Own[Doc]) -> str:  # tpyc: warning(/param 's' is never consumed/)
    return s.text


def another_object(a: str) -> None:
    # One name for one object after the other is no second name.
    m = Doc(a + "2", b"", 0)
    print(said(m))
    m = Doc(a + "3", b"", 0)
    print(said(m))


def eaten_on_one_way(d: Doc, a: str, c: bool) -> str:
    s = Doc(a + "8", b"", 0)
    if c:
        return said(s)
    # Still the function's own on this way: moved. Only the C++ shows it.
    d.text = s.text
    return "stored"


def another_after_it(d: Doc, a: str) -> None:
    s = Doc(a + "9", b"", 0)
    print(said(s))
    s = Doc(a + "10", b"", 0)
    # Nobody was given the new object: moved. Only the C++ shows it.
    d.text = s.text


def another_place(a: str) -> str:
    s = Doc(a + "4", b"", 0)
    t = Doc(a + "5", b"", 0)
    q = s
    print(q.text)
    q = t
    return said(s) + q.text


def both(s: Own[Doc], t: Own[Doc]) -> str:  # tpyc: warning(/param 's' is never consumed/) warning(/param 't' is never consumed/)
    return s.text + "!" + t.text


def beside(s: Own[Doc], x: str) -> str:  # tpyc: warning(/param 's' is never consumed/)
    return s.text + "!" + x


def given_twice(a: str) -> str:
    p = Doc(a + "6", b"", 0)
    z = p
    q = z
    # The second one is a copy that sema makes.
    return both(z, q)  # tpyc: warning(/copies Doc into owned storage/)


def given_beside_its_text(a: str) -> str:
    p = Doc(a + "7", b"", 0)
    z = p
    q = z
    return beside(z, q.text)


def owned(a: str) -> None:
    print("owned")
    for k in range(7):
        print(two_names(a, k))
    print(read_later(a))
    print(eaten(a))
    print(swallowed(a))
    another_object(a)
    d = Doc("empty", b"", 0)
    print(eaten_on_one_way(d, a, True))
    print(eaten_on_one_way(d, a, False))
    print(d.text)
    another_after_it(d, a)
    print(d.text)
    print(another_place(a))
    print(given_twice(a))
    print(given_beside_its_text(a))
