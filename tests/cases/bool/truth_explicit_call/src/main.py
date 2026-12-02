# The truth test is the explicit dunder call at each position: a name, a
# borrowed Optional, a stored field holding a false object, a union, a call
# read once (receiver) or read twice (the test's callback), a value select,
# `not` of a select, any / filter(None) elements, an Any box, an element,
# a module-level union. Unions: part_unions; raising arms: part_raising;
# and/or: part_selects; nested calls, boxes, protocols, iterators,
# pointers, consuming dunders: part_positions.
from typing import Any
from tpy import Own, int32
from part_unions import main as unions_main
from part_raising import main as raising_main
from part_selects import main as selects_main
from part_positions import main as positions_main
from part_fixed import main as fixed_main


# Every B.__bool__ call counts here: a truth dunder reads its object.
calls: list[int32] = [0]


class B:
    def __init__(self, v: bool) -> None:
        self.v = v

    def __bool__(self) -> bool:
        calls[0] += 1
        return self.v


class L:
    def __init__(self, k: int32) -> None:
        self.k = k

    def __len__(self) -> int32:
        return self.k


class H:
    o: B | None

    def __init__(self) -> None:
        self.o = B(False)


class Var:
    def __bool__(self, *args: int32) -> bool:
        return len(args) > 0


class Prop:
    @property
    def __bool__(self) -> bool:
        return True


def opt(b: B) -> B | None:
    return b


def mk(v: bool) -> Own[B]:
    return B(v)


def test_all(b: B, o: B | None, h: H, u: B | L, ls: list[B]) -> None:
    print("name", 1 if b else 0, calls[0])  # tpyc: ok
    print("borrowed opt", 1 if o else 0)  # tpyc: ok
    # a stored field holding B(False): the payload's __bool__, not presence
    print("storage field", 1 if h.o else 0)  # tpyc: ok
    print("union", 1 if u else 0)  # tpyc: ok
    # a call result read twice (presence, then the call): the callback
    print("call opt", 1 if opt(b) else 0, calls[0])  # tpyc: ok
    print("call own", 1 if mk(True) else 0)  # tpyc: ok
    # a `*args` __bool__ called with none, as `Var().__bool__()` is
    print("varargs", bool(Var()))  # tpyc: ok
    x = b or B(True)  # tpyc: ok
    print("select", x is b, calls[0])
    print("not select", not (b or B(False)), calls[0])  # tpyc: ok
    # each element tested until one is true
    print("any", any(ls), calls[0])  # tpyc: ok
    k = 0
    for _ in filter(None, ls):  # tpyc: ok
        k += 1
    print("filter", k, calls[0])
    a: Any = L(1)  # tpyc: ok
    print("any box", bool(a))
    print("elem", 1 if ls[0] else 0, calls[0])  # tpyc: ok
    try:
        # a property __bool__ is read, then not callable
        t = bool(Prop())  # tpyc: ok
        print("property", t)
    except TypeError:
        print("property TypeError")


def main() -> None:
    test_all(B(False), B(True), H(), L(0), [B(False), B(False)])
    unions_main()
    raising_main()
    selects_main()
    positions_main()
    fixed_main()


# A module-level union global: its active member's test, read through the
# global's slot.
gu: B | L = L(0)
print("global union", bool(gu), 1 if gu else 0)  # tpyc: ok
# its explicit twin, the member read through the slot
print("global union explicit", gu.__bool__() if isinstance(gu, B) else len(gu) > 0)  # tpyc: ok
main()
