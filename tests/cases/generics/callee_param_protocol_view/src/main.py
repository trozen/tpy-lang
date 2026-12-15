# A call through a closed generic protocol (`Sink[str]`, `Sink[Rec]`) passes
# its argument as its hand-written concrete twin (`StrSink`, `RecSink`) does:
# no copy of a `str`, the caller's record itself, no refusal of a plain `str`.
from typing import Protocol

import part_open_self
import part_positions


class Rec:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


class Sink[T](Protocol):
    def put(self, x: T | None) -> int: ...


class Keep[T](Protocol):
    def keep(self, x: T) -> int: ...


class StrSink(Protocol):
    def put(self, x: str | None) -> int: ...


class RecSink(Protocol):
    def put(self, x: Rec | None) -> int: ...


class KeepRec(Protocol):
    def keep(self, x: Rec) -> int: ...


class Text:
    def put(self, x: str | None) -> int:
        return -1 if x is None else len(x)


class Bump:
    def put(self, x: Rec | None) -> int:
        if x is None:
            return -1
        x.n += 1
        return x.n

    def keep(self, x: Rec) -> int:
        x.n += 10
        return x.n


def str_generic(s: Sink[str], x: str | None) -> int:
    return s.put(x)  # tpyc: ok


def str_concrete(s: StrSink, x: str | None) -> int:
    return s.put(x)  # tpyc: ok


def plain_generic(s: Sink[str], x: str) -> int:
    # A plain `str` at the `str | None` slot: no refusal.
    return s.put(x)  # tpyc: ok


def plain_concrete(s: StrSink, x: str) -> int:
    return s.put(x)  # tpyc: ok


def rec_generic(s: Sink[Rec], r: Rec | None) -> int:
    return s.put(r)  # tpyc: ok


def rec_concrete(s: RecSink, r: Rec | None) -> int:
    return s.put(r)  # tpyc: ok


def keep_generic(k: Keep[Rec], r: Rec) -> int:
    return k.keep(r)  # tpyc: ok


def keep_concrete(k: KeepRec, r: Rec) -> int:
    return k.keep(r)  # tpyc: ok


def open_bound[T, S: Sink[T]](s: S, x: T | None) -> int:
    # The nearest open shape: a structural protocol call at an open `T`.
    return s.put(x)  # tpyc: ok


class StrSink2(Sink[str], Protocol):
    pass


def inherited_generic(s: StrSink2, x: str | None) -> int:
    # A subprotocol inheriting the requirement binds it at `Sink[str]`.
    return s.put(x)  # tpyc: ok


class HasA(Protocol):
    def aaa(self) -> int: ...


class HasB(Protocol):
    def bbb(self) -> int: ...


class Source[U](Protocol):
    def get(self) -> U: ...


def via_a[T: HasA](s: Source[T]) -> int:
    x = s.get()
    return x.aaa()


def via_b[T: HasB](s: Source[T]) -> int:
    # Same binder name as `via_a`'s, another bound: `x` is a `HasB`.
    x = s.get()
    return x.bbb()  # tpyc: ok


class OnlyB:
    def bbb(self) -> int:
        return 7


class SourceB:
    value: OnlyB

    def __init__(self) -> None:
        self.value = OnlyB()

    def get(self) -> OnlyB:
        return self.value


def main() -> None:
    # Every result is bound before printing, so the pinned line does not
    # depend on the order arguments are evaluated in.
    t = Text()
    a, b_, c, d = (str_generic(t, "ab"), str_concrete(t, "ab"),
                   str_generic(t, None), str_concrete(t, None))
    print("str:", a, b_, c, d)
    a, b_ = plain_generic(t, "abc"), plain_concrete(t, "abc")
    print("plain:", a, b_)
    b = Bump()
    r = Rec(1)
    # The callee writes the caller's record: both spellings alias it.
    g = rec_generic(b, r)
    n1 = r.n
    c1 = rec_concrete(b, r)
    n2 = r.n
    gn, cn = rec_generic(b, None), rec_concrete(b, None)
    print("rec:", g, n1, c1, n2, gn, cn)
    g = keep_generic(b, r)
    n1 = r.n
    c1 = keep_concrete(b, r)
    n2 = r.n
    print("keep:", g, n1, c1, n2)
    o1 = open_bound(t, "xyz")
    o2 = open_bound(b, r)
    print("open:", o1, o2, r.n)
    i1, i2 = inherited_generic(t, "abcd"), inherited_generic(t, None)
    print("inherited:", i1, i2)
    print("binders:", via_b(SourceB()))
    part_open_self.main()
    part_positions.main()


main()
