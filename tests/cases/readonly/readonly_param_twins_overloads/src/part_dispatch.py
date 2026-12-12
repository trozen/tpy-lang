# `@dispatch` variants: a variant's C++ name is spelled from each
# parameter's declared core, so `show_ex(p: readonly[P])` is `show_ex__P`
# as `@readonly show_ro(p: P)` is `show_ro__P`.
from tpy import dispatch, readonly, int32, nocopy, Ptr


@nocopy
class P:
    def __init__(self, n: int32) -> None:
        self.n = n


@dispatch
def show_ex(p: readonly[P]) -> int32:  # tpyc: ok
    return p.n


@dispatch
def show_ex(p: str) -> int32:
    return len(p)


@dispatch
@readonly
def show_ro(p: P) -> int32:
    return p.n


@dispatch
@readonly
def show_ro(p: str) -> int32:
    return len(p)


# An Optional payload's own access is the parameter's access too
# (`opt_ex__P_None`). The `str` variants come first for the CPython
# stand-in of `dispatch`, which does not check union members.
@dispatch
def opt_ex(p: str) -> int32:
    return len(p)


@dispatch
def opt_ex(p: readonly[P] | None) -> int32:  # tpyc: ok
    return -1 if p is None else p.n


@dispatch
@readonly
def opt_ro(p: str) -> int32:
    return len(p)


@dispatch
@readonly
def opt_ro(p: P | None) -> int32:
    return -1 if p is None else p.n


# A pointee's access is not the parameter's own: `Ptr[P]` and
# `Ptr[readonly[P]]` stay two variants (`pt__Ptr_P`, `pt__Ptr_readonly_P`).
# Compiled only: CPython's `dispatch` stand-in cannot tell them apart.
@dispatch
def pt(x: Ptr[P]) -> int32:
    return 3


@dispatch
def pt(x: Ptr[readonly[P]]) -> int32:
    return 4


def ptr_pair(p: Ptr[P], q: Ptr[readonly[P]]) -> int32:
    return pt(p) * 10 + pt(q)  # tpyc: ok


class Meter:
    def __init__(self, k: int32) -> None:
        self.k = k

    @dispatch
    def read_ex(self, p: readonly[P]) -> int32:  # tpyc: ok
        return p.n + self.k

    @dispatch
    def read_ex(self, p: str) -> int32:
        return len(p) + self.k

    @dispatch
    @readonly
    def read_ro(self, p: P) -> int32:
        return p.n + self.k

    @dispatch
    @readonly
    def read_ro(self, p: str) -> int32:
        return len(p) + self.k


def main() -> None:
    p = P(3)
    print("dispatch free", show_ex(p), show_ex("ab"), show_ro(p), show_ro("ab"))
    print("dispatch opt", opt_ex(p), opt_ex(None), opt_ex("ab"), opt_ro(p), opt_ro(None), opt_ro("ab"))
    m = Meter(10)
    print("dispatch method", m.read_ex(p), m.read_ex("ab"), m.read_ro(p), m.read_ro("ab"))
    p.n = 4  # each variant borrowed `p`: the change shows through it
    print("dispatch after", show_ex(p), show_ro(p), opt_ex(p), m.read_ex(p), m.read_ro(p))
