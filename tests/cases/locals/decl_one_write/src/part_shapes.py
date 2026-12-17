# Recursive-alias, borrow-tuple, `Ptr`-hop, readonly and receiver union
# declarations, and and/or selects over pointer and const operands.
from __future__ import annotations
from tpy import Own, Ptr, int32, readonly


type Json = None | bool | int32 | str | list[Json]


def mk_json() -> Own[Json]:
    j: Json = [1, 2]
    return j


class Cell:
    value: int32

    def __init__(self, value: int32) -> None:
        self.value = value

    def __bool__(self) -> bool:
        return self.value != 0

    def wrapper(self) -> int32:
        # A union local bound to the receiver.
        saved: Cell | Other = self  # tpyc: ok
        if isinstance(saved, Cell):
            saved.value += 1
        return self.value

    @readonly
    def peek(self) -> int32:
        # A union local declared readonly bound to the readonly receiver
        # binds const.
        saved: readonly[Cell | Other] = self  # tpyc: ok
        if isinstance(saved, Cell):
            return saved.value
        return -1


class Other:
    value: int32

    def __init__(self, value: int32) -> None:
        self.value = value


class Outer:
    inner: Cell

    def __init__(self, n: int32) -> None:
        self.inner = Cell(n)


class Deep:
    outer: Outer

    def __init__(self, n: int32) -> None:
        self.outer = Outer(n)


class Neg:
    inner: Cell

    def __init__(self, n: int32) -> None:
        self.inner = Cell(n)

    def __neg__(self) -> Neg:
        return self


def neg_field(h: Neg) -> None:
    # A field off a borrow-returning unary dunder's result (`(-(h)).inner`,
    # const: an operator dunder returns readonly); a write through `h` shows.
    x = (-h).inner  # tpyc: ok
    h.inner.value += 3
    print("neg_field", x.value)


def wrapper_alias(s0: Json) -> None:
    # A recursive alias's reference local writes through to its source.
    x = s0  # tpyc: ok
    if isinstance(x, list):
        x.append(9)
    if isinstance(s0, list):
        print("wrapper_alias", len(s0))


def tuple_hop(outer: Outer) -> None:
    # A field off a borrow tuple's element.
    pair = (outer,)
    saved = pair[0].inner  # tpyc: ok
    saved.value += 2
    print("tuple_hop", outer.inner.value)


def ptr_hop(p: Ptr[Deep]) -> None:
    # A chain through a `Ptr` hop binds the pointee's member.
    saved = p.outer.inner  # tpyc: ok
    saved.value += 3
    print("ptr_hop", p.outer.inner.value)


def readonly_member(a: readonly[Cell]) -> int32:
    # A readonly record into a union local declared readonly binds the const
    # pointer union.
    current: readonly[Cell | Other] = a  # tpyc: ok
    if isinstance(current, Cell):
        return current.value
    return -1


def or_pointers(a: Outer, b: Outer) -> None:
    # An and/or over two pointer locals reads their objects.
    p1 = a
    p1 = b
    p2 = b
    p2 = a
    x = (p1 or p2).inner  # tpyc: ok
    x.value += 5
    y = p1 or p2  # tpyc: ok
    y.inner.value += 1
    print("or_pointers", a.inner.value, b.inner.value)


def or_mixed(a: Outer, m: Outer, d: Outer) -> None:
    # One pointer operand and one plain operand, declared and reassigned.
    p = m
    p = a
    x = (p or m).inner  # tpyc: ok
    x.value += 7
    y = p or m  # tpyc: ok
    y.inner.value += 1
    y = d
    z = a.inner
    z = (p or a).inner
    z.value += 2
    print("or_mixed", a.inner.value, m.inner.value, d.inner.value)


def and_pointers(a: Outer, b: Outer) -> None:
    # An `and` over two pointer locals reads their objects too.
    p1 = a
    p1 = b
    p2 = b
    p2 = a
    x = (p1 and p2).inner  # tpyc: ok
    x.value += 5
    y = p1 and p2  # tpyc: ok
    y.inner.value += 1
    print("and_pointers", a.inner.value, b.inner.value)


def or_const(a: readonly[Outer], b: Outer) -> int32:
    # An and/or with a const operand is const.
    x = (a or b).inner  # tpyc: ok
    return x.value


def main() -> None:
    wrapper_alias(mk_json())
    neg_field(Neg(2))
    tuple_hop(Outer(1))
    d = Deep(1)
    ptr_hop(d)
    print("readonly_member", readonly_member(Cell(4)))
    c = Cell(6)
    print("receiver_union", c.wrapper(), c.peek())
    or_pointers(Outer(1), Outer(2))
    or_mixed(Outer(1), Outer(2), Outer(3))
    and_pointers(Outer(1), Outer(2))
    print("or_const", or_const(Outer(3), Outer(4)))
