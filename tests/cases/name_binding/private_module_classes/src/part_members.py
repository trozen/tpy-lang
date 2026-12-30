# Exceptions, a @dynamic protocol, and generator, async, property and `__eq__`
# members, of same-named classes.
import asyncio
from pkg import A, B
from pkg._a import Fault, Refused, checked
from pkg._b import Fault as FaultB, Shape
from tpy import int32


def thrown(second: bool) -> str:
    try:
        if second:
            raise FaultB("b")
        raise Fault("a")
    # The handler above the one that matches is of the other module.
    except Fault as e:
        return "Fault a " + str(e)
    except FaultB as e:
        return "Fault b " + str(e)


def returned(n: int32) -> str:
    try:
        return str(checked(n))
    except Refused:
        return "refused a"


class Corner(Shape):
    asked: int32

    def __init__(self) -> None:
        self.asked = 0

    def sides(self) -> int32:
        self.asked += 1
        return 4


# part_shapes.py has the same over `_a.Shape`.
def sides(s: Shape) -> int32:
    return s.sides()


async def totals() -> None:
    a = A()
    b = B()
    print("async", await a.total(), await b.total(), a.log, b.log)


def main() -> None:
    print("except", thrown(False), thrown(True))
    print("error return a", returned(1), returned(-1))
    corner = Corner()
    print("dynamic b", sides(corner), corner.asked)
    a = A()
    b = B()
    a.log.append("more")
    b.log.append("other")
    print("generator", list(a.items()), list(b.items()))
    print("property", a.last, b.last)
    print("equal", a == A(), b == B())
    asyncio.run(totals())
