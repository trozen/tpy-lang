# Texts of an object that is handed over: a text that was read before keeps what it had.
from tpy import *


class T:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    def keep(self, name: str) -> "T":
        self.name = name
        return self


class Copied:
    n: int32
    name: str

    def __init__(self, t: T, name: str) -> None:
        # Before this, `name` is what `t` had.
        t.name = "taken, long enough for the heap"
        self.n = 1
        self.name = name


# The warnings that `p` is never consumed are right: it is changed, and ends with the function.
def show(p: Own[T], s: str) -> None:  # tpyc: warning(/never consumed/)
    p.name = "changed, long enough for the heap"
    print("show", s)


def behind(s: str, p: Own[T]) -> None:  # tpyc: warning(/never consumed/)
    p.name = "changed, long enough for the heap"
    print("behind", s)


def second(p: Own[T], q: T) -> None:  # tpyc: warning(/never consumed/)
    s = q.name
    p.name = "changed, long enough for the heap"
    print("second", s)


def owned() -> None:
    a = T("a, long enough for the heap")
    # The object goes in as a copy, as the text beside it is one of its own.
    show(a, a.name)  # tpyc: warning(/copies T/)
    b = T("b, long enough for the heap")
    behind(b.name, b)  # tpyc: warning(/copies T/)
    c = T("c, long enough for the heap")
    x = c.name
    # Nothing reads `c` any more, so it is moved, and the text was copied before.
    behind(x, c)
    second(T("d"), T("e, long enough for the heap"))
    f = T("f, long enough for the heap")
    # The constructor changes the object that it takes the text from.
    g = Copied(f, f.name)
    print("owned", g.name)
    print("owned", f.name)
    f = T(f.name + "!")
    f.keep(f.name + "?").name += "."
    print("owned", f.name)
