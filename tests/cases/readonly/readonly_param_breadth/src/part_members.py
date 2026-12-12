# A readonly argument at a method's parameter, at a constructor's
# (`@readonly` is refused on `__init__`, so only the spelled form there) and
# as the key of a subscript through a protocol's `__getitem__`.
from dataclasses import dataclass
from typing import Protocol, Self
from fixtures import P
from tpy import readonly, int32


class Ruler:
    def __init__(self, base: int32) -> None:
        self.base = base

    @readonly
    def measure_ro(self, p: P, q: P) -> str:
        return f"{self.base + p.w} {p is q}"

    def measure_ex(self: readonly[Self], p: readonly[P],
                   q: readonly[P]) -> str:
        return f"{self.base + p.w} {p is q}"


class Reading:
    w: int32
    same: bool

    def __init__(self, p: readonly[P], q: readonly[P]) -> None:
        self.w = p.w
        self.same = p is q


@readonly
def method_pass(r: Ruler, p: P) -> str:
    return f"{r.measure_ro(p, p)} {r.measure_ex(p, p)}"  # tpyc: ok


@readonly
def ctor_pass(p: P) -> str:
    reading = Reading(p, p)  # tpyc: ok
    return f"{reading.w} {reading.same}"


@dataclass(frozen=True)
class Key:
    k: int32


class LookupRo(Protocol):
    @readonly
    def __getitem__(self, k: Key) -> int32: ...


class LookupEx(Protocol):
    def __getitem__(self, k: readonly[Key]) -> int32: ...


def lookup_ro(d: LookupRo, k: readonly[Key]) -> int32:
    return d[k]  # tpyc: ok


def lookup_ex(d: LookupEx, k: readonly[Key]) -> int32:
    return d[k]  # tpyc: ok


def main() -> None:
    key = Key(7)
    # A dict stores its keys, so the literal copies `key`; the key is
    # frozen, so the copy is not observable.
    d = {key: 42}  # tpyc: warning(/copies Key into owned storage/)
    print("protocol subscript", lookup_ro(d, key), lookup_ex(d, key))
    r = Ruler(100)
    p = P(4)
    for _ in range(2):
        print("method", method_pass(r, p))
        print("constructor", ctor_pass(p))
        p.w += 1
