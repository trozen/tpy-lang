# C++ const follows the declared access: a key callback that writes the
# operand min / max / sorted hand it builds; the parts cover other positions.
from typing import Callable, Iterator

import part_box
import part_class_arg
import part_closure
import part_except
import part_fixed
import part_loop_rebind
import part_positions
import part_pure
import part_ro_keys
import part_union_lend


class P:
    v: int
    seen: int

    def __init__(self, v: int) -> None:
        self.v = v
        self.seen = 0


def touch(p: P) -> int:
    p.seen += 1
    return p.v


def offset_key(off: int) -> Callable[[P], int]:
    def k(p: P) -> int:  # tpyc: warning(/copies 'off'/)
        return p.v + off
    return k


def seen(ps: list[P]) -> str:
    out: list[int] = []
    for p in ps:
        out.append(p.seen)
    return str(out)


def values(ps: list[P]) -> str:
    out: list[int] = []
    for p in ps:
        out.append(p.v)
    return str(out)


def walk(ps: list[P]) -> Iterator[P]:
    for p in ps:
        yield p


def key_list() -> None:
    ps = [P(2), P(5), P(1), P(5)]
    # The key writes each element of the list it walks.
    lo = min(ps, key=touch)  # tpyc: ok
    hi = max(ps, key=lambda p: touch(p))  # tpyc: ok
    print("list", lo.v, hi.v, seen(ps))
    # The result is the source's own element.
    hi.v = 9
    print("list after", values(ps))


def value(p: P) -> int:
    return p.v


def key_generator() -> None:
    xs = [P(4), P(2), P(6)]
    # A key that only reads runs over the steps of a generator, which min /
    # max copy (warned); a writing key there is refused
    # (error_minmax_writing_key_copied_source).
    lo = min(walk(xs), key=value)  # tpyc: warning(/copies P/)
    hi = max(walk(xs), key=lambda p: p.v)  # tpyc: warning(/copies P/)
    print("gen", lo.v, hi.v, seen(xs))


def key_operands() -> None:
    a = P(3)
    b = P(1)
    c = P(3)
    # The two- and three-operand forms call the key on each operand.
    lo = min(a, b, key=touch)  # tpyc: ok
    hi = max(a, b, c, key=lambda p: touch(p))  # tpyc: ok
    print("operands", lo.v, hi.v, a.seen, b.seen, c.seen)
    # A tie keeps the first operand, and the result is that operand.
    hi.v = 8
    print("operands after", a.v, c.v)
    off = 1

    def k(p: P) -> int:
        return p.v + off

    # A nested key and a key from a factory take the operand as a mutable
    # reference.
    f = offset_key(2)
    print("operands keys", max(a, b, key=k).v, min(a, b, c, key=f).v)  # tpyc: ok


def key_sorted() -> None:
    ps = [P(2), P(1)]
    # sorted runs the key on the copies it sorts (warned); the result holds
    # the written elements, as CPython's does.
    out = sorted(ps, key=touch)  # tpyc: warning(/copies P elements/)
    print("sorted", values(out), seen(out), values(ps))


def main() -> None:
    key_list()
    key_generator()
    key_operands()
    key_sorted()
    part_except.main()
    part_closure.main()
    part_ro_keys.main()
    part_box.main()
    part_union_lend.main()
    part_class_arg.main()
    part_loop_rebind.main()
    part_pure.main()
    part_positions.main()
    part_fixed.main()


main()
