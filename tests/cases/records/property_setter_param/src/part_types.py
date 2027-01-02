# The setter's parameter type: containers, an Optional, a union, a tuple, a
# class's own `T`, a nested class, a class that cannot be copied, text.
from typing import Protocol
from tpy import int32, nocopy, Own, readonly
from fixtures import B, C


class Outer:
    class Inner:
        n: int32

        def __init__(self, n: int32) -> None:
            self.n = n


@nocopy
class N:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Many:
    k: int32
    _n: N
    _s: str
    _l: list[int32]

    def __init__(self) -> None:
        self.k = 0
        self._n = N(0)
        self._s = ""
        self._l = []

    @property
    def xs(self) -> int32:
        return self.k

    @xs.setter
    def xs(self, v: list[int32]) -> None:
        v.append(9)

    @property
    def total(self) -> int32:
        return self.k

    @total.setter
    def total(self, v: readonly[list[int32]]) -> None:
        self.k = sum(v)

    @property
    def items(self) -> list[int32]:
        return self._l

    @items.setter
    def items(self, v: Own[list[int32]]) -> None:
        self._l = v

    @property
    def d(self) -> int32:
        return self.k

    @d.setter
    def d(self, v: dict[str, int32]) -> None:
        v["k"] = 9

    @property
    def s(self) -> int32:
        return self.k

    @s.setter
    def s(self, v: set[int32]) -> None:
        v.add(9)

    @property
    def opt(self) -> int32:
        return self.k

    @opt.setter
    def opt(self, v: B | None) -> None:
        if v is not None:
            v.n += 10
        else:
            self.k += 1

    @property
    def u(self) -> int32:
        return self.k

    @u.setter
    def u(self, v: B | C) -> None:
        if isinstance(v, B):
            v.n += 10
        else:
            v.n += 20

    @property
    def t(self) -> int32:
        return self.k

    @t.setter
    def t(self, v: tuple[B, int32]) -> None:
        v[0].n += v[1]

    @property
    def inner(self) -> int32:
        return self.k

    @inner.setter
    def inner(self, v: Outer.Inner) -> None:
        v.n += 10

    @property
    def lent(self) -> int32:
        return self.k

    @lent.setter
    def lent(self, v: N) -> None:
        v.n += 10

    @property
    def nc(self) -> N:
        return self._n

    @nc.setter
    def nc(self, v: Own[N]) -> None:
        self._n = v

    @property
    def name(self) -> str:
        return self._s  # tpyc: warning(/returns a copy of str field/)

    @name.setter
    def name(self, v: str) -> None:
        self._s = v


class Kept:
    """Setters with a qualified Optional, union and tuple parameter."""
    o: B | None
    w: B | C
    t: tuple[B, int32]

    def __init__(self) -> None:
        self.o = None
        self.w = C(0)
        self.t = (B(0), 0)

    @property
    def read(self) -> int32:
        return 0

    @read.setter
    def read(self, v: readonly[B | None]) -> None:
        print("readonly optional", v.n if v is not None else -1)

    @property
    def opt(self) -> int32:
        return self.o.n if self.o is not None else -1

    @opt.setter
    def opt(self, v: Own[B | None]) -> None:
        self.o = v

    @property
    def u(self) -> int32:
        return 0

    @u.setter
    def u(self, v: Own[B | C]) -> None:
        self.w = v

    @property
    def pair(self) -> int32:
        return self.t[0].n + self.t[1]

    @pair.setter
    def pair(self, v: Own[tuple[B, int32]]) -> None:
        self.t = v


class G[T]:
    _t: list[T]

    def __init__(self) -> None:
        self._t = []

    @property
    def t(self) -> int32:
        return len(self._t)

    @t.setter
    def t(self, v: T) -> None:
        print("generic", len(self._t))

    @property
    def kept(self) -> int32:
        return len(self._t)

    @kept.setter
    def kept(self, v: Own[T]) -> None:
        self._t.append(v)


class Bumps(Protocol):
    def bump(self) -> None: ...


class GB[T: Bumps]:
    k: int32

    def __init__(self) -> None:
        self.k = 0

    @property
    def t(self) -> int32:
        return self.k

    @t.setter
    def t(self, v: T) -> None:
        v.bump()


def main() -> None:
    m = Many()
    xs = [1]
    m.xs = xs  # tpyc: ok
    print("list", xs)
    m.total = xs  # tpyc: ok
    print("readonly list", m.total)
    m.k = 0
    m.items = xs  # tpyc: warning(/copies list\[int32\] into owned storage/)
    print("own list copy", m.items, xs)
    m.items = xs  # tpyc: ok
    print("own list", m.items)
    d = {"a": 1}
    m.d = d  # tpyc: ok
    print("dict", d)
    s = {1}
    m.s = s  # tpyc: ok
    print("set", sorted(s))
    x = B(1)
    m.opt = x  # tpyc: ok
    m.opt = None  # tpyc: ok
    print("optional", x.n, m.k)
    c = C(1)
    m.u = x  # tpyc: ok
    m.u = c  # tpyc: ok
    print("union", x.n, c.n)
    m.t = (x, 5)  # tpyc: ok
    print("tuple", x.n)
    i = Outer.Inner(1)
    m.inner = i  # tpyc: ok
    print("nested", i.n)
    n = N(1)
    m.lent = n  # tpyc: ok
    print("nocopy lent", n.n)
    m.nc = n  # tpyc: ok
    m.nc.n += 1
    print("nocopy given", m.nc.n)
    m.name = "a" + "b"  # tpyc: ok
    print("str", m.name)
    gi = G[int32]()
    k = 3
    # A value goes straight in, with no temporary.
    gi.t = k  # tpyc: ok
    gb = GB[B]()
    gb.t = x  # tpyc: ok
    print("generic class", x.n)
    q = Kept()
    q.read = x  # tpyc: ok
    q.read = None  # tpyc: ok
    q.opt = B(5)  # tpyc: ok
    print("own optional", q.opt)
    q.opt = None  # tpyc: ok
    print("own optional", q.opt)
    q.u = B(9)  # tpyc: ok
    w = q.w
    if isinstance(w, B):
        print("own union", w.n)
    q.pair = (B(4), 2)  # tpyc: ok
    print("own tuple", q.pair)
    gk = G[B]()
    gk.kept = B(3)  # tpyc: ok
    gk.kept = x  # tpyc: ok
    gk._t[1].n += 1
    print("own generic", gk.kept, gk._t[1].n)
