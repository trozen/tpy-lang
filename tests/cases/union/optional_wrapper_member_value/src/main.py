# A member value at the pointer form `Expr | None` is built into the `Expr`
# temporary the plain `Expr` parameter binds, never a null pointer.
from typing import Callable
from tpy import Own, int32, readonly
from fixtures import Expr, check, grow, peek
from part_default_gate import main as gate_main
from part_defaults import main as defaults_main
from part_narrowed import main as narrowed_main
from part_positions import main as positions_main
from part_rebind import main as rebind_main

# Not `Local`: part_defaults declares one (BUGS.md#same-name-recursive-alias-two-modules-gpp).
type Here = int32 | list[Here]


class C:
    got: int32

    def __init__(self, x: Expr | None) -> None:
        self.got = 8 if x is None else 11

    def m(self, x: Expr | None) -> int32:
        return 8 if x is None else 11


class D(C):
    def __init__(self) -> None:
        # The base constructor's parameter takes the member value too.
        super().__init__(0)  # tpyc: ok


class Host[T]:
    def m(self, x: T | None) -> int32:
        return 8 if x is None else 11


# An alias over a record of the entry module: its wrapper follows the
# records, so the omitted default is filled at the call.
type Expr2 = int32 | Node


class Node:
    items: list[Expr2]

    def __init__(self) -> None:
        self.items = []


def entry_plain(x: Expr2 = 0) -> int32:
    return 11


type Tree[T] = T | list[Tree[T]]


# A generic alias of the entry module: its wrapper is incomplete at the
# prototype too, so the omitted default is filled at the call.
def tree_check(x: Tree[int32] | None = 0) -> int32:
    return 8 if x is None else 11


def lc(x: Here | None) -> int32:
    return 8 if x is None else 11


class Holder:
    items: list[Expr]

    def __init__(self) -> None:
        self.items = [1]


class K:
    def __eq__(self, o: Expr | None) -> bool:
        return o is None


def local(x: Expr | None) -> int32:
    return 8 if x is None else 11


def ro(x: readonly[Expr] | None) -> int32:
    if x is None:
        return 8
    return 11


def push(x: Expr | None) -> None:
    if x is not None:
        grow(x)


def whole(x: Expr | None) -> Expr | None:
    return x


def narrowed_param(x: Expr | None) -> Expr | None:
    if x is None:
        return None
    return x


def via_call(x: Expr | None) -> Expr | None:
    return whole(x)


def elem(xs: list[Expr]) -> Expr | None:
    return xs[0]


def ro_whole(x: readonly[Expr | None]) -> readonly[Expr | None]:
    return x


def ro_inner(x: readonly[Expr] | None) -> readonly[Expr] | None:
    return x


def owned() -> Own[Expr | None]:
    # The owning return is the lever for a member value.
    return 0  # tpyc: ok


def args() -> None:
    v = 7
    # Positional and keyword arguments: the `Expr` the callee sees.
    print("args", check(0), check(x=0), check(7), check(v), check(int32(0)))  # tpyc: ok
    print("args spellings", check(-0), check(0x0))  # tpyc: ok
    print("args readonly", ro(0))  # tpyc: ok
    f: Callable[[Expr | None], int32] = local
    print("args callable", f(0))  # tpyc: ok


def receivers() -> None:
    c = C(0)  # tpyc: ok
    print("method", c.got, c.m(0), D().got)  # tpyc: ok
    # A generic class instantiated at a same-module alias.
    print("generic class", Host[Here]().m(0))  # tpyc: ok


def operator() -> None:
    k = K()
    # The operand at the dunder's parameter is an `Expr`, never None.
    print("operator", k == 0)  # tpyc: ok


def list_member() -> None:
    lv: list[Expr] = [1]
    # A live list is copied into the wrapper, as the plain `Expr` parameter
    # copies it; the warning names that copy.
    # BUGS.md#record-at-recursive-alias-param-copied
    print("list var", peek(lv))  # tpyc: warning(/copies list\[Expr\] into Expr parameter/)
    print("list var after", len(lv))
    h = Holder()
    # A field holding a member is copied the same way
    # (BUGS.md#record-at-recursive-alias-param-copied).
    print("list field", peek(h.items), len(h.items))  # tpyc: warning(/copies list\[Expr\] into Expr parameter/)
    ll: list[Here] = [1]
    # A same-module alias's copy warns alike
    # (BUGS.md#record-at-recursive-alias-param-copied).
    print("list local", lc(ll), len(ll))  # tpyc: warning(/copies list\[Here\] into Here parameter/)
    last: list[Expr] = [1, 2]
    # The last use moves the list in: the callee grows the wrapper's list.
    print("list last", check(last))  # tpyc: ok


def narrowed() -> None:
    m: Expr = [1]
    if isinstance(m, list):
        # A narrowed name lends its own storage: the callee's append shows.
        print("narrowed", check(m), len(m))  # tpyc: ok


def returns() -> None:
    e: Expr = [1]
    xs: list[Expr] = [3]
    # An existing wrapper returns as the pointer it is: the caller's object.
    r = whole(e)  # tpyc: ok
    print("return whole", local(r))
    push(r)
    if isinstance(e, list):
        print("return aliased", len(e))
    print("return forms", narrowed_param(e) is None, via_call(e) is None,
          elem(xs) is None, ro_whole(e) is None, ro_inner(e) is None)  # tpyc: ok
    o = owned()
    print("return owned", o is None)


def main() -> None:
    args()
    returns()
    receivers()
    operator()
    list_member()
    narrowed()
    defaults_main()
    rebind_main()
    positions_main()
    narrowed_main()
    print("entry default", entry_plain())
    print("entry generic", tree_check(), tree_check(0))  # tpyc: ok
    gate_main()


# A module-level statement passes the temporary as a body does.
print("module", check(0))  # tpyc: ok
main()
