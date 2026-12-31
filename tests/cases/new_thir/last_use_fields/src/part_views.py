# A variable that only looks at a field or at another variable: that one is needed as long as
# something still reads it, not until the end of its list of statements.
from tpy import *
from fixtures import Doc, louder


def read_before(d: Doc, a: str) -> None:
    s = Doc(a + "1", b"", 0)
    v = s.text
    print(v)
    # Moved: nothing reads `v` any more, though it is still there.
    d.text = s.text


def read_after(d: Doc, a: str) -> None:
    s = Doc(a + "2", b"", 0)
    v = s.text
    # A copy.
    d.text = s.text
    d.text = "x"
    print(v)


def by_way_of_another(d: Doc, a: str) -> None:
    s = Doc(a + "3", b"", 0)
    q = s
    v = q.text
    w = v
    # A copy: `w` looks at what `v` looks at.
    d.text = s.text
    d.text = "x"
    print(w)


def declared_before_it(d: Doc, a: str) -> None:
    s = Doc(a + "12", b"", 0)
    w: str
    v = s.text
    w = v
    # A copy, also where `w` is declared before `v`, which it looks at.
    d.text = s.text
    d.text = "x"
    print(w)


def of_a_variable(d: Doc, a: str) -> None:
    t = a + "4"
    v = t
    print(v)
    # Moved.
    d.text = t


def of_a_variable_read_after(d: Doc, a: str) -> None:
    t = a + "5"
    v = t
    # A copy.
    d.text = t
    d.text = "x"
    print(v)


def on_one_way(d: Doc, a: str, c: bool) -> None:
    s = Doc(a + "6", b"", 0)
    v = s.text
    if c:
        # Moved: only the other way reads `v`.
        d.text = s.text
    else:
        print(v)


def in_a_loop(d: Doc, a: str) -> None:
    s = Doc(a + "7", b"", 0)
    v = s.text
    for i in range(2):
        print(v)
        # A copy: the next round reads `v`.
        d.text = s.text


def returned(a: str) -> str:
    s = Doc(a + "8", b"", 0)
    v = s.text
    print(v)
    # Moved.
    return s.text


def beside_a_view(a: str) -> str:
    s = Doc(a + "9", b"", 0)
    v = s.text
    w = v
    # The other operand reads the text by way of `w`, so it is worked out first.
    return s.text + louder(w)


def beside_a_view_of_a_variable(a: str) -> str:
    t = a + "10"
    v = t
    return t + louder(v)


def the_view_itself(a: str) -> str:
    s = Doc(a + "11", b"", 0)
    v = s.text
    # A copy: the right one is the text itself.
    return s.text + v


def of_a_number(d: Doc, n: int) -> None:
    s = Doc("", b"", n * n)
    v = s.size
    print(v)
    # Moved.
    d.size = s.size


def views(a: str) -> None:
    print("views")
    d = Doc("empty", b"", 0)
    read_before(d, a)
    print(d.text)
    read_after(d, a)
    by_way_of_another(d, a)
    declared_before_it(d, a)
    of_a_variable(d, a)
    print(d.text)
    of_a_variable_read_after(d, a)
    on_one_way(d, a, True)
    on_one_way(d, a, False)
    print(d.text)
    in_a_loop(d, a)
    print(d.text)
    print(returned(a))
    print(beside_a_view(a))
    print(beside_a_view_of_a_variable(a))
    print(the_view_itself(a))
    of_a_number(d, 10 ** 20)
    print(d.size)
