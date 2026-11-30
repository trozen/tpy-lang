# Where a generic `V | None` local's fresh value lives: a value V holds it in
# the local, so returning it is right; a first declaration in a branch from a
# field of a temporary takes the slot the twin's pointer local takes; a
# `ValueType` bound holds it in the local at every instantiation, with no slot;
# a rebinding walrus evaluates to the local.
from typing import Optional
from tpy import Own, ValueType, copy, int32, readonly


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


class Holder[V]:
    val: V | None

    def __init__(self, v: V | None) -> None:
        self.val = v  # tpyc: warning(/may copy V \| None into field/)


# a reassignment from copy() returned: the value itself at a value V
def ret_copy[V](x: V, c: bool) -> V | None:
    m: V | None = None
    if c:
        m = copy(x)  # tpyc: ok
    return m


# a first declaration in a branch, read only there
def branch_if[V](o: V | None, c: bool) -> bool:
    if c:
        m = Holder[V](o).val  # tpyc: ok
        return m is None
    return True


def branch_for[V](o: V | None, n: int32) -> int32:
    count: int32 = 0
    for _ in range(n):
        m = Holder[V](o).val  # tpyc: ok
        if m is not None:
            count += 1
    return count


def mk_vt[T: ValueType](x: T, c: bool) -> Own[T | None]:
    if c:
        return x
    return None


# a `ValueType`-bounded local first declared in a branch, and reassigned
def vt_branch[T: ValueType](x: T, c: bool) -> bool:
    if c:
        m = mk_vt(x, True)  # tpyc: ok
        return m is None
    return True


def vt_reassign[T: ValueType](x: T) -> str:
    m = mk_vt(x, False)  # tpyc: ok
    first = m is None
    m = mk_vt(x, True)  # the local takes the value, no slot  # tpyc: ok
    return str(first) + " " + str(m is None)


# a readonly first declaration from a call result, then None
def ro_rebind[V](d: dict[str, Optional[readonly[V]]], k: str) -> str:
    m = d.get(k, None)  # tpyc: warning(/may copy readonly\[V\] \| None into local 'm'/)
    first = m is None
    m = None
    return str(first) + " " + str(m is None)


def empty[V](x: V | None) -> bool:
    return x is None


def kept[V](x: V) -> bool:
    return True


# a rebinding walrus: the whole local at a `V | None` parameter, its payload
# at a `V` one
def walrus_whole[V](x: V) -> bool:
    m: V | None = None
    return empty(m := copy(x))  # tpyc: ok


def walrus_payload[V](x: V) -> bool:
    m: V | None = None
    return kept(m := copy(x))  # tpyc: ok


def main() -> None:
    print("scope_ret int", ret_copy(5, True), ret_copy(5, False))
    oi: int32 | None = 1
    ni: int32 | None = None
    op: P | None = P(4)
    print("scope_branch int", branch_if(oi, True), branch_if(ni, True),
          branch_for(oi, 2), branch_for(ni, 2))
    print("scope_branch P", branch_if(op, True), branch_for(op, 2))
    print("scope_vt int", vt_branch(3, True), vt_branch(3, False),
          vt_reassign(3))
    print("scope_vt bool", vt_branch(False, True), vt_reassign(False))
    ri: dict[str, Optional[readonly[int32]]] = {"a": 1}
    rp: dict[str, Optional[readonly[P]]] = {"a": P(1)}
    print("scope_ro", ro_rebind(ri, "a"), ro_rebind(rp, "a"), ro_rebind(rp, "z"))
    print("scope_walrus", walrus_whole(1), walrus_whole(P(2)),
          walrus_payload(3), walrus_payload(P(4)))
