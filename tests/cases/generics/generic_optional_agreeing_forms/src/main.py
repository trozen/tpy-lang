# A generic `T | None` result or local compiles and runs at type arguments
# whose trait form agrees with the concrete twin's.
from typing import Callable, Protocol
from tpy import int32, dynamic
import part_positions
import part_unions
import part_readonly
import part_ro_storage
import part_ro_lifted
import part_ro_forms
import part_ro_borrows
import part_ro_loops


def opt[T](x: T) -> T | None:
    return x


def held[T](x: T) -> bool:
    p: T | None = x
    return p is not None


@dynamic
class Shape(Protocol):
    def area(self) -> int32: ...


class Sq:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def area(self) -> int32:
        return self.n * self.n


class C:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def three() -> int32:
    return 3


def main() -> None:
    # tuple holding a callable: the runtime and the compiler both call it a value
    cb: Callable[[], int32] = three
    t = opt((cb, 1))  # tpyc: ok
    if t is not None:
        print("tuple", t[0](), t[1])
    print("tuple local", held((cb, 1)))  # tpyc: ok
    # @dynamic protocol: a reference type on both sides
    s: Shape = Sq(2)
    rs = opt(s)  # tpyc: ok
    if rs is not None:
        print("dynamic", rs.area())
    print("dynamic local", held(s))  # tpyc: ok
    # class: the result aliases the caller's object
    c = C(1)
    rc = opt(c)  # tpyc: ok
    if rc is not None:
        rc.n = 5
    print("class", c.n)
    # value and str arguments
    print("int32", opt(4), held(4))  # tpyc: ok
    print("str", opt("s"), held("s"))  # tpyc: ok
    # a bodyless binding at agreeing arguments: the result aliases the element
    d = {"a": C(1)}
    dc = d.get("a")  # tpyc: ok
    if dc is not None:
        dc.n = 7
    print("dict.get class", d["a"].n)
    di = {"a": 3}
    print("dict.get int32", di.get("a"), di.get("z"))  # tpyc: ok
    part_positions.main()
    part_unions.main()
    part_readonly.main()
    part_ro_storage.main()
    part_ro_lifted.main()
    part_ro_forms.main()
    part_ro_borrows.main()
    part_ro_loops.main()


main()
