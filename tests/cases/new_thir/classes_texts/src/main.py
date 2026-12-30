# Texts, bytes and big numbers in objects. A name for one of them keeps what it had when the object
# gets another, also where the object is changed through a second name or inside a call.
from tpy import *
from part_looks import P, bump, chosen, looks
from part_owned import owned

LONG = ", long enough for the heap"


class R:
    name: str
    big: int
    raw: bytes

    def __init__(self, name: str, big: int) -> None:
        self.name = name
        self.big = big
        self.raw = b"r"

    def rename(self, name: str) -> int32:
        self.name = name + "!"
        return 1

    def renamed(self, old: str) -> None:
        self.name = "gone"
        print("renamed", "was")
        print("renamed", old)

    def reset(self) -> "R":
        self.name = "reset" + LONG
        return self

    def cleared(self) -> "R":
        self.big = 1
        self.raw = b"cleared"
        return self

    def swap(self, other: "R") -> None:
        t = self.name
        self.name = other.name
        other.name = t

    def merge(self, other: "R") -> None:
        self.name += other.name


def pick(s: str, k: int32) -> None:
    print("pick", s)
    print("pick", k)


def same(r: R) -> R:
    return r


def update(x: R, y: R) -> int32:
    x.name = "updated" + LONG
    return len(y.name)


def use(p: R, q: R) -> None:
    s = p.name
    # `q` may be the object that `s` looks at.
    q.name = "changed" + LONG
    print("use", s)


def quiet(p: R) -> int32:
    s = p.name
    print("quiet", s)
    return len(s)


def suffix(r: R) -> str:
    r.name = "suffix" + LONG
    return "?"


def plain() -> None:
    r = R("first" + LONG, 5)
    s = r.name
    # `s` keeps the first text.
    r.name = "second" + LONG
    print("plain", s)
    print("plain", r.name)
    pick(r.name, r.rename("third" + LONG))
    r.renamed(r.name)
    r.big = r.big * 100000000000000000000
    # The same for a number and for bytes.
    b = r.big
    r.big += 1
    print("plain", b)
    print("plain", r.big)
    raw = r.raw
    r.raw += b"aw"
    print("plain", raw)
    print("plain", r.raw)


def two_objects() -> None:
    x = R("x", 1)
    y = R("y" + LONG, 2)
    # The call beside the text changes another object first, and then the one that has it.
    pick(y.name, update(x, y))
    pick(y.name, update(y, y))
    x.swap(y)
    print("two_objects", y.name)
    # Two objects, and one object for both parameters.
    use(x, y)
    use(x, x)
    print("two_objects", x.name)
    s = x.name
    x = R("another", 3)
    print("two_objects", s)
    n = quiet(x)
    print("two_objects", n)


def inside_a_place() -> None:
    r = R("old" + LONG, 1)
    # The text is read before `reset` puts another one there.
    r.reset().name = r.name
    print("inside_a_place", r.name)
    # The same for a number and for bytes.
    r.big = 100000000000000000000000000000000000000000
    r.cleared().big = r.big
    r.raw = b"raw, long enough for the heap"
    r.cleared().raw = r.raw
    print("inside_a_place", r.big)
    print("inside_a_place", r.raw)
    r.name += suffix(r)
    print("inside_a_place", r.name)
    q = r
    r.name = r.name + q.name + suffix(q)
    print("inside_a_place", r.name)
    # A text of an object that is gone after the statement.
    t = R("gone" + LONG, 1).name
    u = same(R("also gone" + LONG, 1)).name
    print("inside_a_place", t)
    print("inside_a_place", u)


def appended() -> None:
    a = R("", 1)
    b = R("ab", 2)
    for i in range(1000):
        # The text on the left grows in its place.
        a.merge(b)
        a.name += "c"
    print("appended", len(a.name))
    b.merge(b)
    b.name = b.name + b.name
    print("appended", b.name)


def main() -> None:
    plain()
    two_objects()
    inside_a_place()
    appended()
    owned()
    looks()


main()
p = P(3, "of the module")
if p.n > 0:
    # The same in the code of a module, whose variable the object is.
    s = chosen(p, p.n, bump(p)).name
    p.n += 1
    print("module", s)
