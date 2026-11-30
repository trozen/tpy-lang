# Locals in a generic body, and the qualified and bounded spellings: a
# `T | None` local holds the instantiation's form, as the twin's local does.
from typing import Protocol
from tpy import int32, ValueType, Send, Sync, readonly
from fixtures import C, V, opt, nothing, show


def local_of[T](x: T, keep: bool) -> T | None:
    p: T | None = None  # tpyc: ok
    if keep:
        p = x  # converted into the local's form  # tpyc: ok
    return p


def local_noinit[T](x: T, keep: bool) -> T | None:
    p: T | None
    if keep:
        p = x
    else:
        p = None
    return p


def local_bound[T: ValueType](x: T, keep: bool) -> T | None:
    p: T | None = None
    if keep:
        p = x
    return p


def local_branch[T](x: T, keep: bool) -> T | None:
    if keep:
        p = opt(x)  # first bound in a branch: predeclared empty
    else:
        p = nothing(x)
    return p


def local_call[T](x: T) -> T | None:
    p = opt(x)
    q = p
    p = None
    if q is not None:
        return q
    return p


def lent_select[T](x: T, take: bool) -> T | None:
    # A select arm that is a borrowed call result needs no storage of the
    # local's own: it converts into the form as a plain read does.
    m: T | None = opt(x) if take else None  # tpyc: ok
    return m


def get_select[T](d: dict[str, T], take: bool) -> T | None:
    m: T | None = d.get("k") if take else None  # a borrowed lookup arm  # tpyc: ok
    return m


class Named(Protocol):
    def name(self) -> str: ...


class N:
    def __init__(self, n: str) -> None:
        self.n = n

    def name(self) -> str:
        return "N"


def bound_opt[T: Named](x: T) -> T | None:
    return x


def ro_opt[T](x: readonly[T]) -> readonly[T] | None:
    return x


def ro_none[T](x: readonly[T]) -> readonly[T] | None:
    return None


def send_none[T](x: Send[T]) -> T | None:
    return None


def send_opt[T](x: Send[T]) -> T | None:
    return x


def sync_opt[T](x: Sync[T]) -> T | None:
    return x


def vsend[T: ValueType](x: Send[T]) -> T | None:
    return x  # a ValueType-bounded qualified parameter  # tpyc: ok


def wrap_send[T: ValueType](x: Send[T]) -> Send[T] | None:
    return x  # tpyc: ok


def wrap_sro[T: ValueType](x: Send[readonly[T]]) -> Send[readonly[T]] | None:
    return x  # tpyc: ok


class SyncHolder[T: ValueType]:
    _v: Sync[T] | None

    def __init__(self, v: Sync[T]) -> None:
        self._v = v  # a qualified ctor store  # tpyc: ok

    def get(self) -> Sync[T] | None:
        return self._v


class VBox[T: ValueType]:
    v: T | None

    def __init__(self, v: Send[T]) -> None:
        self.v = v

    def get(self) -> T | None:
        return self.v

    def clear(self) -> None:
        self.v = None


def local() -> None:
    # a local in a generic body, kept and left None
    show("local i", local_of(5, True))
    show("local in", local_of(5, False))
    show("local b", local_of(False, True))
    show("local bn", local_of(False, False))
    show("local s", local_of("s", True))
    t = local_of((False,), True)
    print("local t", t)
    tn = local_of((False,), False)
    print("local tn", tn)
    show("local ni", local_noinit(7, True))
    show("local nn", local_noinit(7, False))
    show("local nb", local_noinit(False, True))
    show("local nbn", local_noinit(False, False))
    v = local_bound(V("v"), True)
    if v is not None:
        print("local v", v.s)
    show("local vb", local_bound(False, True))
    show("local vbn", local_bound(False, False))
    print("local br", local_branch(3, True), local_branch(3, False),
          local_branch(False, True), local_branch(False, False))
    show("local ci", local_call(8))
    show("local cb", local_call(False))
    c = C(1)
    rc = local_of(c, True)
    if rc is not None:
        rc.n = 9
    print("local c", c.n)
    print("local cn", local_of(c, False) is None)
    # the borrowed select arms alias the caller's objects
    rs = lent_select(c, True)
    if rs is not None:
        rs.n = 11
    print("local lent select", c.n, lent_select(c, False) is None,
          lent_select(3, True), lent_select(False, True))
    d = {"k": C(2)}
    g = get_select(d, True)
    if g is not None:
        g.n = 22
    print("local get select", d["k"].n, get_select(d, False) is None,
          get_select({"k": 5}, True))


def qualified() -> None:
    # protocol-bounded T; readonly[T] | None; Send / Sync payloads
    n = N("n")
    nb = bound_opt(n)
    if nb is not None:
        nb.n = "m"
    print("bound", n.n)
    show("ro i", ro_opt(3))
    show("ro b", ro_opt(False))
    show("ro bn", ro_none(False))
    rv = ro_opt(V("v"))
    if rv is not None:
        print("ro v", rv.s)
    show("send i", send_opt(4))
    show("send b", send_opt(False))
    show("send bn", send_none(False))
    show("sync i", sync_opt(5))
    show("sync b", sync_opt(False))
    # ValueType-bounded Send return + ctor store
    show("bounded i", vsend(6))
    show("bounded b", vsend(False))
    show("bounded box", VBox[int32](7).get())
    show("bounded boxb", VBox[bool](False).get())
    print("bounded q", wrap_send(3), wrap_send(False), wrap_sro(4),
          wrap_sro(False), SyncHolder[int32](5).get(),
          SyncHolder[bool](False).get())
    vb = VBox[bool](False)
    vb.clear()
    show("bounded boxn", vb.get())


def main() -> None:
    local()
    qualified()
