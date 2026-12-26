# One line per filed disagreement between a copy decision and the C++, but for
# those named only in tests/copy_verdict_known.txt. No output shows the copy.
from typing import Any, Iterator, Protocol, Self
from tpy import Own, Ptr, copy, int32
import part_elements


class P:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v

    def get(self) -> int32:
        return self.v


class Q:
    w: int32

    def __init__(self, w: int32) -> None:
        self.w = w


class Hooked:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v

    def __copy__(self) -> Own["Hooked"]:
        return Hooked(self.v + 1)


class HasV(Protocol):
    def get(self) -> int32: ...


class Err(Exception):
    def __init__(self, n: int32) -> None:
        super().__init__("err")
        self.n = n


class Steps[T]:
    data: list[T]
    at: int32

    def __init__(self, data: list[T]) -> None:
        self.data = data  # tpyc: warning(/copies list\[T\] into field/)
        self.at = 0

    def __iter__(self) -> Self:
        return self

    def __next__(self) -> T:
        if self.at >= len(self.data):
            raise StopIteration
        self.at += 1
        return self.data[self.at - 1]


def make() -> Own[list[P]]:
    return [P(1), P(2)]


def make_mixed(q: Hooked) -> tuple[Own[Hooked], Hooked]:
    return Hooked(1), q


def make_union() -> Own[P | Q]:
    return P(1)


def key(p: P) -> int32:
    return p.v


def any_union() -> None:
    u = make_union()
    _a: Any = u  # tpyc: copy_gap(any-boxed-borrowed-optional-escapes, missing, TpyVarDecl.init)
    print("any", isinstance(u, P))


def fresh_copy(q: Hooked) -> int32:
    ts = [copy(make_mixed(q))]  # tpyc: copy_gap(copy-fresh-value-skips-copy-hook, missing, TpyArrayLiteral.elements at 0)
    return len(ts)


def protocol_alias(p: HasV) -> int32:
    q = p  # tpyc: copy_gap(protocol-param-local-alias-copies, extra, TpyVarDecl.init)
    return q.get()


def iterator_alias(ps: list[P]) -> int32:
    y = reversed(ps)
    w = y  # tpyc: copy_gap(iterator-alias-copies-position, extra, TpyVarDecl.init)
    n = 0
    for p in w:
        n += p.v
    return n


def narrowed_member() -> int32:
    u = make_union()
    if isinstance(u, P):
        both: list[P | Q] = [u, Q(2)]  # tpyc: copy_gap(narrowed-owned-union-member-return-copies, extra, TpyArrayLiteral.elements)
        return len(both)
    return 0


def frame_union(p: P) -> Iterator[int32]:
    u: P | Q = p  # tpyc: copy_gap(resumable-union-local-copies-reference, extra, TpyVarDecl.init)
    yield 1
    yield u.v if isinstance(u, P) else 0


def fresh_source() -> int32:
    return len(list(iter(make())))  # tpyc: copy_gap(filter-fresh-source-collect-copies-unwarned, extra, TpyCall.param 0)


def tuple_bind[T](p: T, q: P) -> tuple[Own[T], P]:
    t = (p, q)  # tpyc: copy_gap(generic-tuple-bind-copy-unwarned, extra, TpyVarDecl.init at 0)
    return t  # tpyc: warning(/may copy T into owned storage/)


def make_pair[T](x: Own[T]) -> Own[tuple[T, int32]]:
    return (x, 1)


def tuple_reseat[T](a: Own[T], b: Own[T]) -> int32:
    c = make_pair(a)
    w = make_pair(b)
    y = c  # tpyc: copy_gap(open-t-tuple-reseat-storage-residue, extra, TpyVarDecl.init at 0)
    y = w  # tpyc: copy_gap(open-t-tuple-reseat-storage-residue, extra, TpyVarDecl.init at 0)
    return y[1] + c[1] + w[1]


def captured(x: Own[P]) -> int32:  # tpyc: warning(/never consumed/)
    def g() -> Own[P]:
        return x  # tpyc: copy_gap(nested-def-captured-own-return-copies, silent, TpyReturn.value)

    return g().v


def pointers() -> int32:
    p = P(1)
    ps: list[Ptr[P]] = []
    ps.append(p)
    qs = list(Steps(ps))  # tpyc: warning(/copies Ptr\[P\] elements/) copy_gap(copy-warning-ptr-element-held, missing, TpyCall.param 0)
    return len(qs)


def winner() -> int32:
    u = max(P(5), P(6), key=key)  # tpyc: copy_gap(min-max-key-winner-copied, extra, TpyVarDecl.init)
    return u.v


def handler() -> Iterator[int32]:
    try:
        raise Err(3)
    except Err as e:
        kept = e  # tpyc: copy_gap(handler-name-frame-local-copies, extra, TpyVarDecl.init)
        yield kept.n


def main() -> None:
    any_union()
    print("fresh copy", fresh_copy(Hooked(1)))
    p = P(7)
    print("alias", protocol_alias(p), iterator_alias([P(1), P(2)]))
    print("union", narrowed_member(), sum(frame_union(p)))
    print("source", fresh_source(), pointers())
    print("tuple", tuple_bind(p, P(2))[1].v, tuple_reseat(P(1), P(2)))
    print("captured", captured(P(1)))
    print("winner", winner())
    print("handler", list(handler()))
    part_elements.main()


main()
