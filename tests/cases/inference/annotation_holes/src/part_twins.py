# Each `_` declaration below behaves and renders as its spelled twin: a
# borrowed or readonly value, nested lists, hole-free parts typing their
# positions, an enclosing `T`, a closure body and instance fields.
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Callable, Final, Optional

from tpy import Send, StrView, int32, int64, int8, readonly, uint8


class Bag:
    items: list[int]

    def __init__(self) -> None:
        self.items = [1, 2]

    def get(self) -> list[int]:
        return self.items

    # The receiver's readonly is the binding's, as for `ys: list[int]`.
    @readonly
    def count(self) -> int:
        ys: _ = self.items  # tpyc: type(/list\[int\]/)
        return len(ys)


# A borrowed parameter binds the same object: the caller sees the writes.
def borrow(xs: list[int], ds: dict[str, int]) -> None:
    ys: list[_] = xs  # tpyc: type(/list\[int\]/)
    ys.append(3)
    d: dict[str, _] = ds  # tpyc: type(/dict\[str, int\]/)
    d["z"] = 26


# A readonly parameter's readonly is the binding's.
def size(xs: readonly[list[int]]) -> int:
    x: _ = xs  # tpyc: type(/list\[int\]/)
    return len(x)


# The enclosing `T` the annotation spells stays `T`; the hole is the key.
# Both warn alike: storing `v` in the dict copies a `T` that is not a value
# type.
def keyed[T](v: T) -> int:
    d: dict[_, T] = {"k": v}  # tpyc: type(/dict\[str, T\]/) warning(/may copy T/)
    d_t: dict[str, T] = {"k": v}  # tpyc: warning(/may copy T/)
    return len(d) + len(d_t)


def nested() -> None:
    # Every nested list literal is a list, as in `list[list[int32]]`.
    x: _ = [[1]]  # tpyc: type(/list\[list\[int32\]\]/)
    x[0].append(2)
    z: _ = [[[1, 2]]]  # tpyc: type(/list\[list\[list\[int32\]\]\]/)
    z[0][0].append(3)
    print("nested:", x, z)


def hinted() -> None:
    # The spelled parts type their positions: no BigInt warning.
    d: dict[int64, _] = {5000000000: "a"}  # tpyc: ok type(/dict\[int64, str\]/)
    e: dict[_, int64] = {"a": 5000000000}  # tpyc: ok type(/dict\[str, int64\]/)
    g: dict[_, int32 | None] = {"a": 1, "b": None}  # tpyc: type(/dict\[str, int32 \| None\]/)
    ys: list[tuple[_, int64]] = [(1, 5000000000)]  # tpyc: ok
    f: Callable[[int32], _] = lambda x: x + 1  # tpyc: type(/Callable\[\[int32\], int32\]/)
    print("hinted:", d, e, g, ys, f(2))


def closure() -> int32:
    # A `_` in a nested def's body.
    def inner() -> int32:
        k: _ = 4  # tpyc: type(int32)
        return k + 1
    return inner()


def mk_bytes() -> bytes:
    return b"abcd"


# A whole `_` from a str / bytes view is the unannotated binding, whose
# storage follows its bindings: owned here, its source being rebound, and
# owned from a temporary's slice, as `z_t = mk_bytes()[0:1]` is.
def views() -> None:
    s = "  value-long-enough-to-live-on-the-heap  "
    x: _ = s.strip()  # tpyc: type(str)
    x_t = s.strip()
    b = b"abcdef"
    bx: _ = b[1:3]  # tpyc: type(bytes)
    bx_t = b[1:3]
    z: _ = mk_bytes()[0:1]  # tpyc: type(bytes)
    z_t = mk_bytes()[0:1]
    s = "other"
    b = b"x"
    print("views:", x, x_t, bx, bx_t, z, z_t, s, b)


def mk_str() -> str:
    return "temporary-long-enough-to-live-on-the-heap"


# A nested `_` from a view matches the unannotated binding's class too:
# `o` owns as `o_t: str | None` does, so it survives the list's change,
# and a temporary's slice fills `str | None` as the spelled twin does.
def nested_views(ps: list[str]) -> None:
    o: _ | None = ps[0].strip()  # tpyc: type(/str \| None/)
    o_t: str | None = ps[0].strip()
    ps.clear()
    ps.append("replacement-long-enough-to-live-on-the-heap")
    m: _ | None = mk_str()[1:]  # tpyc: type(/str \| None/)
    m_t: str | None = mk_str()[1:]
    print("nested views:", o, o_t, m, m_t)


# A str / bytes local whose storage is decided later fills the hole with
# its class, as its spelled twin is written.
def pending_locals(p: str, b: bytes) -> None:
    tmp = p.strip()
    v: _ | None = tmp  # tpyc: type(/str \| None/)
    v_t: str | None = tmp
    btmp = b[1:]
    w: _ | None = btmp  # tpyc: type(/bytes \| None/)
    w_t: bytes | None = btmp
    print("pending locals:", v, v_t, w, w_t)


# Nothing rebinds the source: `v` stays a view, as `v_t` does.
def views_kept(p: str) -> None:
    v: _ = p.strip()  # tpyc: type(StrView)
    v_t = p.strip()
    print("views kept:", v, v_t)


class Other:
    S: Final[str] = "hi"
    # A spelled view stays a view.
    V: Final[StrView] = "ok"


class Color(Enum):
    RED = 1
    BLUE = 2


class Fields:
    # A literal default types the field as its spelled twin.
    i: _ = 5  # tpyc: ok
    i_t: int32 = 5
    f: _ = 2.5  # tpyc: ok
    f_t: float = 2.5
    t: _ = "s"  # tpyc: ok
    t_t: str = "s"
    b: _ = True  # tpyc: ok
    b_t: bool = True
    # A negated int or float literal.
    n: _ = -5  # tpyc: ok
    n_t: int32 = -5
    nf: _ = -2.5  # tpyc: ok
    nf_t: float = -2.5
    # An enum member.
    c: _ = Color.BLUE  # tpyc: ok
    c_t: Color = Color.BLUE
    # A fixed-int constructor of an in-range literal, nested `_` included.
    x: _ = int64(4)  # tpyc: ok
    x_t: int64 = int64(4)
    m: _ = int8(-128)  # tpyc: ok
    m_t: int8 = int8(-128)
    w: _ = uint8(255)  # tpyc: ok
    w_t: uint8 = uint8(255)
    o: Optional[_] = int64(3)  # tpyc: ok
    o_t: Optional[int64] = int64(3)
    # A `Final[str]` constant is the `str` it is written as, owned as
    # `s: str = Other.S` (its view storage is no type the source spells).
    s: _ = Other.S  # tpyc: ok
    # A `Final[StrView]` constant is the view it is written as, as
    # `v: StrView = Other.V`.
    v: _ = Other.V  # tpyc: ok
    v_t: StrView = Other.V

    def __init__(self) -> None:
        pass


@dataclass
class Record:
    z: _ = int64(6)  # tpyc: ok
    s: _ = Other.S  # tpyc: ok


class Marked:
    # A filled marker is asserted and gone, as on `Send[int32]`.
    x: Send[_] = 42  # tpyc: ok
    x_t: Send[int32] = 42

    def __init__(self) -> None:
        pass


@dataclass
class MarkedRecord:
    x: Send[_] = 7  # tpyc: ok
    x_t: Send[int32] = 7


def main() -> None:
    bag = Bag()
    xs = [1]
    ds = {"a": 1}
    borrow(xs, ds)
    print("borrow:", xs, ds)
    zs: list[_] = bag.items  # tpyc: type(/list\[int\]/)
    zs.append(5)
    r: list[_] = bag.get()  # tpyc: type(/list\[int\]/)
    r.append(6)
    print("member:", bag.items, bag.count())
    print("readonly:", size([4, 5]))
    print("rigid:", keyed(3))
    nested()
    hinted()
    print("closure:", closure())
    fields = Fields()
    fields.s += "!"
    rec = Record()
    rec.s += "?"
    print("fields:", fields.i, fields.i_t, fields.f, fields.f_t, fields.t,
          fields.t_t, fields.b, fields.b_t, fields.n, fields.n_t, fields.nf,
          fields.nf_t, fields.c, fields.c_t)
    print("fields ctor:", fields.x + 5000000000, fields.x_t + 5000000000,
          fields.m, fields.m_t, fields.w, fields.w_t, fields.o, fields.o_t)
    print("fields const:", fields.s, rec.z, rec.s, fields.v, fields.v_t)
    m = Marked()
    m.x += 1
    mr = MarkedRecord()
    print("marked:", m.x, m.x_t, mr.x, mr.x_t, mr == MarkedRecord(7, 7))
    views()
    nested_views(["  source-long-enough-to-live-on-the-heap  "])
    views_kept("  kept  ")
    pending_locals(" text ", b"abcd")
