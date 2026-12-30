# Variables of a module that hold objects, each changed through another name or in a function. One
# that a function names has its object for good; one that only the module names is like a local.
from tpy import *


class P:
    n: int32
    name: str

    def __init__(self, n: int32, name: str) -> None:
        self.n = n
        self.name = name

    def bump(self, by: int32) -> int32:
        self.n += by
        return self.n

    @readonly
    def twice(self) -> int32:
        return self.n * 2

    def merge(self, other: "P") -> None:
        self.name += other.name


class Counter:
    n: int32

    def __init__(self) -> None:
        # The variable of the module, not the field.
        self.n = n


n = 10
p = P(1, "one, long enough for the heap")
# A second name for one object.
q = p
q.n = 5
src = P(1, "source, long enough for the heap")
dst = P(2, "target")


def same(a: P) -> P:
    return a


def current() -> P:
    return p


def source() -> P:
    src.name = "changed, long enough for the heap"
    return dst


def touch() -> None:
    p.n += 1


def show(a: readonly[P]) -> None:
    print("show", a.twice())
    print("show", a.name)


def other_name(a: P) -> str:
    a.name = "new"
    return "!"


def recursive(a: P, k: int32) -> None:
    # The second call gives it the object of the module.
    if k == 0:
        a.name = "changed inside, long enough for the heap"
        return
    recursive(p, k - 1)


def kept_text() -> None:
    s = p.name
    recursive(P(2, "a"), 1)
    print("kept_text", s)
    print("kept_text", p.name)
    src.name = src.name + other_name(src)
    print("kept_text", src.name)


def handed_over(a: Own[P]) -> Own[P]:
    s = p.name
    a.name = "handed over"
    # The object of the module still has its text.
    print("handed_over", s)
    return a


def later() -> int32:
    return last.n


touch()
show(p)
print("second name", q.n)
# Both calls change the one object.
print("bump", p.bump(1) * 100 + p.bump(1))
print("Counter", Counter().n)
# The object of the module, by way of a function.
current().n += 1
print("current", q.n)

# Another object for the first name; the second one keeps the old one.
p = P(20, "two, long enough for the heap")
touch()
print("new object", p.n)
print("new object", q.n)
if p.n > 5:
    p = P(77, "in a branch, long enough for the heap")
    w = P(3, "only here")
    w.merge(w)
    print("branch", w.name)
touch()
show(current())

for i in range(3):
    r = P(i, "a round, long enough for the heap")
    # The second name belongs to the round, too.
    t = r
    t.n += 10
    current().n += r.n
    print("round", r.n)
k = 0
while k < 2:
    # The object has no name of its own.
    u = same(P(k + 10, "lent, long enough for the heap"))
    u.n += 1
    print("lent", u.n)
    k += 1
print("rounds", p.n)

kept_text()
b = handed_over(P(4, "b"))
b.n += 1
print("handed_over", b.n)
print("handed_over", b.name)
# The text is read before `source` changes the object that has it.
source().name = src.name
print("source", dst.name)
# A function names it, so the object that is only lent stays, too.
last = same(P(8, "lent for good, long enough for the heap"))
last.n += 1
print("later", later())
