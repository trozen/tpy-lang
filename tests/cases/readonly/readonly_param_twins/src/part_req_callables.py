# A Callable parameter of a protocol requirement and of its member, spelled
# plain, `readonly[...]` or under `@readonly`: readonly protects nothing over
# a callable, so each spelling is the plain callable parameter and a call
# reaches the caller's stateful callable, never a copy.
from typing import Protocol, Callable
from tpy import readonly, int32, dynamic


class Counter:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def __call__(self) -> int32:
        self.n += 1
        return self.n


@dynamic
class DynEx(Protocol):
    def call(self, f: readonly[Callable[[], int32]]) -> int32: ...


@dynamic
class DynRo(Protocol):
    @readonly
    def call(self, f: Callable[[], int32]) -> int32: ...


class StatEx(Protocol):
    def call(self, f: readonly[Callable[[], int32]]) -> int32: ...


class StatRo(Protocol):
    @readonly
    def call(self, f: Callable[[], int32]) -> int32: ...


# Structural conformers, one per member spelling.
class CallEx:
    @readonly
    def call(self, f: readonly[Callable[[], int32]]) -> int32:
        return f()


class CallRo:
    @readonly
    def call(self, f: Callable[[], int32]) -> int32:
        return f()


class CallPlain:
    def call(self, f: Callable[[], int32]) -> int32:
        return f()


# Nominal subclasses override the virtual in the other spelling.
class SubEx(DynEx):
    def call(self, f: Callable[[], int32]) -> int32:  # tpyc: ok
        return f()


class SubRo(DynRo):
    @readonly
    def call(self, f: readonly[Callable[[], int32]]) -> int32:  # tpyc: ok
        return f()


def dyn_ex(r: DynEx, f: Callable[[], int32]) -> int32:
    return r.call(f)  # tpyc: ok


def dyn_ro(r: DynRo, f: Callable[[], int32]) -> int32:
    return r.call(f)  # tpyc: ok


def stat_ex(r: StatEx, f: Callable[[], int32]) -> int32:
    return r.call(f)  # tpyc: ok


def stat_ro(r: StatRo, f: Callable[[], int32]) -> int32:
    return r.call(f)  # tpyc: ok


class StatPlain(Protocol):
    def call(self, f: Callable[[], int32]) -> int32: ...


# A `readonly[Callable]` argument reaches a requirement's plain `Callable`:
# the call runs the caller's counter.
def fwd_ex(r: StatPlain, f: readonly[Callable[[], int32]]) -> int32:
    return r.call(f)  # tpyc: ok


def main() -> None:
    f: Callable[[], int32] = Counter()
    # Each call bumps the caller's counter; the last read sees every bump.
    print("req-callable: dynamic adapter", dyn_ex(CallEx(), f), dyn_ex(CallRo(), f),
          dyn_ex(CallPlain(), f), dyn_ro(CallEx(), f), dyn_ro(CallRo(), f), f())
    print("req-callable: dynamic subclass", dyn_ex(SubEx(), f), dyn_ro(SubRo(), f), f())
    print("req-callable: static", stat_ex(CallEx(), f), stat_ex(CallRo(), f),
          stat_ex(CallPlain(), f), stat_ro(CallEx(), f), stat_ro(CallRo(), f), f())
    print("req-callable: forwarded", fwd_ex(CallPlain(), f), fwd_ex(CallEx(), f), f())
