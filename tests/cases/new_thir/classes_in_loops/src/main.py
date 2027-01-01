# New objects in a loop for a name that lives longer than the loop: one place, which each round
# fills again. No name that would need an older object is read. Here: the code of a module.
from tpy import *
from fixtures import Pair, Point, long, show
from part_functions import functions

# A function reads `g`, so its place is there for as long as the program; it is no object that is
# made once.
g = Point(0, "none")


def current() -> int:
    g.n += 1
    return g.n


for i in range(3):
    g = Point(i * 10, long("round"))
    print("current", current())
show(g)

# Only this code names `h` and `part`.
h = Point(0, "none")
part = h
for i in range(3):
    h = Point(h.n + i, h.name + ".")
    o = Pair(i)
    part = o.b  # tpyc: warning(/'part' will not keep the object/)
    part.n += 100
h.n += 1
show(h)
show(part)

# A part of an object that a function can reach, too.
inside = Pair(1).a


def rename() -> None:
    inside.name = "renamed"


n = 0
while n < 3:
    whole = Pair(n)
    inside = whole.a  # tpyc: warning(/'inside' will not keep the object/)
    n += 1
    if n == 2:
        rename()
    show(inside)
inside.n += 1
print("whole", whole.a.n)
functions()
