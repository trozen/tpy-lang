# Each position spells `T = readonly[C]` in its own form, as the twin does:
# an expected payload or a view borrows `const C`, a `{T}` template argument
# is `const C`, and a binding constructing a `T` holds `storage_t<T>`'s `C`.
from typing import Callable, Protocol
from tpy import int32, readonly, Span, error_return, ReturnException, make_default, copy
from tpy.unsafe import (unsafe_alloc, unsafe_alloc_n, unsafe_free, unsafe_init,
                        unsafe_const_cast, unsafe_drop, unsafe_load)


class C:
    def __init__(self, s: str = "DEFAULT") -> None:
        self.s = s

    def __str__(self) -> str:
        return self.s

    def bump(self) -> None:
        self.s += "!"

    def size(self) -> int32:
        return len(self.s)


class Bad(Exception, ReturnException):
    pass


@error_return(Bad)
def chk[T](x: T, bad: bool) -> T:
    if bad:
        raise Bad()
    return x


def error_return_ro(c: readonly[C], m: C) -> None:
    try:
        r = chk(c, False)  # the expected payload borrows `const C`  # tpyc: ok
        m.s = "CHANGED"
        print("form error_return", str(r))
        chk(c, False)  # a discarded result  # tpyc: ok
        print("form error_return ok")
        chk(c, True)
    except Bad:
        print("form error_return err")
    try:
        print("form error_return int32", chk(4, False))
    except Bad:
        pass


def alloc[T](x: T) -> int32:
    p = unsafe_alloc[T]()  # an explicit `{T}`: `storage_t<T>`'s `C`  # tpyc: ok
    unsafe_init(p, x)  # tpyc: warning(/may copy T into owned storage/)
    n = 1
    unsafe_free(p)
    return n


def alloc_ro[T](x: T) -> int32:
    p = unsafe_alloc[readonly[T]]()  # `{T}` at an open `readonly[T]`: `C`  # tpyc: ok
    unsafe_free(unsafe_const_cast(p))
    return 2


def alloc_ro_n[T](x: T) -> str:
    p = unsafe_alloc_n[readonly[T]](2)  # `{T}` at an open `readonly[T]`  # tpyc: ok
    q = unsafe_const_cast(p)  # tpyc: ok
    unsafe_init(q, copy(x))  # tpyc: ok
    s = str(unsafe_load(p, 0))
    unsafe_drop(q)
    unsafe_free(q)
    return s


def template_ro_n(c: readonly[C], m: C) -> None:
    r = alloc_ro_n(c)
    m.s = "CHANGED"  # the slot holds its own copy, as `copy(x)` says
    print("form template alloc_n ro", r, alloc_ro_n(3), str(c))


def template_ro(c: readonly[C]) -> None:
    print("form template", str(make_default[readonly[C]]()))  # `C{}`  # tpyc: ok
    print("form template class", str(make_default[C]()))  # tpyc: ok
    print("form template alloc", alloc(c))
    print("form template alloc ro", alloc_ro(c), alloc_ro(C()), alloc_ro(3))


def total[T](xs: Span[T]) -> int32:
    kept: list[T] = []
    return len(xs) + len(kept)


def total_ro[T](xs: Span[readonly[T]]) -> int32:
    return len(xs)


def span_ro(xs: Span[readonly[C]], m: C) -> None:
    n = total(xs)  # `std::span<unowned_t<T>>`, `std::span<const C>`  # tpyc: ok
    m.s = "CHANGED"
    print("form span", n, str(xs[0]))
    # `Span[readonly[T]]` spells `T`'s borrow form, as `Span[T]` does
    print("form span readonly", total_ro(xs))  # tpyc: ok


def span_int(xs: Span[int32]) -> None:
    print("form span int32", total(xs))
    print("form span readonly int32", total_ro(xs))  # tpyc: ok


def pick[T](a: T, b: T, k: bool) -> T:
    if k:
        return a
    return b


def acc_local[T](x: T, y: T) -> T:
    acc = pick(x, y, True)  # an open-result pointer local: `const C*`  # tpyc: ok
    acc = pick(acc, y, False)
    return acc


def reseat_ro(r: readonly[C], s: readonly[C], m: C) -> None:
    z = acc_local(r, s)
    m.s = "CHANGED"
    print("form reseat", str(z))
    print("form reseat int32", acc_local(1, 2))


type Tree[T] = T | list[Tree[T]]


class Box[T]:
    ts: list[Tree[T]]

    def __init__(self) -> None:
        self.ts = []


def alias_ro() -> None:
    b = Box[readonly[C]]()
    t: Tree[readonly[C]] = C("LEAF")  # `Tree<C>`, the class `Box<C>` holds  # tpyc: ok
    b.ts.append(t)
    print("form alias", len(b.ts))


def tlen[T](xs: list[T]) -> int32:
    return len(xs)


class Lens:
    def tlen[T](self, xs: list[T]) -> int32:
        return len(xs)


def nested_ro(c: readonly[C]) -> None:
    ts: list[tuple[readonly[C], int32]] = [(c, 1)]  # tpyc: warning(/copies C into owned storage/)
    print("form nested free", tlen(ts))  # `tlen<std::tuple<C, int32_t>>`  # tpyc: ok
    print("form nested method", Lens().tlen(ts))  # tpyc: ok


def cb_direct[T](x: T) -> bool:
    f: Callable[[], T | None] = lambda: x  # tpyc: warning(/lambda at line \d+ may keep/) warning(/may copy T into owned storage/)
    return f() is None  # the callable's own Optional, read in place  # tpyc: ok


def cb_bound[T](x: T) -> bool:
    f: Callable[[], T | None] = lambda: x  # tpyc: warning(/lambda at line \d+ may keep/) warning(/may copy T into owned storage/)
    g: T | None = f()  # a value `T`: the trait form is the Optional  # tpyc: ok
    return g is None


def make[T](x: T) -> Callable[[], T | None]:
    return lambda: x  # tpyc: warning(/lambda at line \d+ may keep/) warning(/may copy T into owned storage/)


def cb_ident[T](x: T, f: Callable[[T], T]) -> bool:
    g: T | None = f(x)  # the callable returns `T`, which the trait form holds  # tpyc: ok
    return g is None


def callable_ro(c: readonly[C]) -> None:
    print("form callable direct", cb_direct(c))
    print("form callable bound int32", cb_bound(3))
    print("form callable escaped int32", make(5)() is None)  # tpyc: ok
    f: Callable[[C], C] = lambda y: y
    m = C("ORIGINAL")
    print("form callable ident class", cb_ident(m, f))


class Bump(Protocol):
    def bump(self) -> None: ...


def look[T: Bump](x: T) -> int32:
    return 1


def bound_ro(c: readonly[C]) -> None:
    print("form bound", look(c))  # a bound `T` the body never writes through  # tpyc: ok


def ident_ro(c: C) -> readonly[C]:
    return c


def ident(c: C) -> C:
    return c


def map_ro(cs: list[C]) -> None:
    for c in map(ident_ro, cs):  # `builtin_map<const C>` yields `const C` borrows  # tpyc: ok
        print("form map ro", str(c))
    cs[1].bump()  # the map left the caller's elements in place, not copies
    print("form map ro after", str(cs[1]))
    for d in map(ident, cs):  # at `C` the map yields mutable borrows  # tpyc: ok
        d.bump()
    print("form map class", str(cs[0]))


class Sized(Protocol):
    def size(self) -> int32: ...


def walk[T: Sized](xs: list[T], f: Callable[[T], T]) -> int32:
    n = 0
    for y in map(f, xs):  # `{U}` at an open `T := readonly[C]`  # tpyc: ok
        n += y.size()
    return n


def ident_ro_ro(c: readonly[C]) -> readonly[C]:
    return c


def map_open() -> None:
    cs: list[readonly[C]] = [C("AB"), C("C")]
    print("form map open", walk(cs, ident_ro_ro))


def main() -> None:
    c = C("ORIGINAL")
    error_return_ro(c, c)
    template_ro(C("ORIGINAL"))
    cs = [C("ORIGINAL"), C("B")]
    span_ro(cs, cs[0])
    span_int([1, 2, 3])
    d = C("ORIGINAL")
    reseat_ro(C("FIRST"), d, d)
    alias_ro()
    nested_ro(C("ORIGINAL"))
    callable_ro(C("ORIGINAL"))
    bound_ro(C("ORIGINAL"))
    map_ro([C("ORIGINAL"), C("B")])
    map_open()
    e = C("ORIGINAL")
    template_ro_n(e, e)
