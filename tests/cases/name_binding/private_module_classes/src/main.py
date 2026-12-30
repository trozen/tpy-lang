# Same-named classes, enums and protocols of a package and of its private
# modules are the ones their own files define, as with public module names.
import pkg
import part_members
import part_protocols
import part_records
import part_shapes
from pkg import A, B, _a, _b
from pkg._b import Refused, checked
from pkg._sub import X as Sub
from pkg._sub._deep import X as Deep
from tpy import int32


# A class of the same name over the one it extends.
class X(A):
    def twice(self) -> str:
        return self.tag() * 2


class Y(B):
    def twice(self) -> str:
        return self.tag() * 2


def grow_a(x: A) -> None:
    x.log.append("grown")


def grow_b(x: B) -> None:
    x.log.insert(0, "grown")


def which(x: A | B) -> str:
    if isinstance(x, B):
        x.log.append("is b")
        return "B"
    x.log.append("is a")
    return "A"


def arm(x: A | B) -> str:
    match x:
        case B():
            return "B"
        case A():
            return "A"


# part_members.py has the same handler over `_a.Refused`.
def returned(n: int32) -> str:
    try:
        return str(checked(n))
    except Refused:
        return "refused b"


def main() -> None:
    a = A()
    b = B()
    own = pkg.X()
    # Each class has its own methods.
    print("methods", a.tag(), b.tag(), own.tag(), a.only_a(), b.only_b(a), a.log)
    # A parameter aliases the argument.
    grow_a(a)
    grow_b(b)
    print("parameters", a.log, b.log)
    print("union", which(a), which(b), arm(a), arm(b), a.log[-1], b.log[-1])
    x = X()
    grow_a(x)
    y = Y()
    grow_b(y)
    print("subclass a", x.twice(), x.log, isinstance(x, _a.X))
    print("subclass b", y.twice(), y.log, isinstance(y, _b.X))
    held_a = [a]
    held_b = {"b": b}
    held_a[0].log.append("held a")
    held_b["b"].log.append("held b")
    print("containers", held_a[0].log, held_b["b"].log)
    # A private package's class beside its own private module's.
    sub = Sub()
    deep = Deep()
    sub.log.append("one")
    deep.log.append("two")
    print("private package", sub.log, deep.log)
    print("error return b", returned(2), returned(-1))
    part_shapes.main()
    part_members.main()
    part_records.main()
    part_protocols.main()


main()
