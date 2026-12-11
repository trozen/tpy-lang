# Per-call defaults whose constructor takes its arguments in a
# `**kw: Unpack[TD]` region, or is named in a class body through a nested
# class's nested class, or takes builtin conversions of a `Final` and a
# negated one: each judged as written.
from typing import Final, TypedDict, Unpack
from tpy import ValueType, int32, int64
from durs import Dur

K: Final[int32] = 3


class Opts(TypedDict, total=False):
    a: int64


class Q(ValueType):
    n: int64

    def __init__(self, **kw: Unpack[Opts]) -> None:
        self.n = kw.get("a", 0)


# keyword region: the written keyword, and none at all
def region(p: Q = Q(a=7), e: Q = Q()) -> int64:  # tpyc: ok
    return p.n * 10 + e.n


class Host:
    class A:
        class B(ValueType):
            n: int64

            def __init__(self, n: int64) -> None:
                self.n = n

    # class body: `A.B` through the body's own `A`
    @staticmethod
    def f(v: A.B = A.B(4)) -> int64:  # tpyc: ok
        return v.n


class P(ValueType):
    n: int32

    def __init__(self, a: int32, b: int32) -> None:
        self.n = a * 10 + b


# constructor arguments: a conversion of a Final, a negated Final, and a
# conversion nested in another constructor's argument; each renders the
# check its written twin does (BUGS.md#neg-of-final-checked,
# BUGS.md#widening-ctor-of-final-checked)
def conv(p: P = P(int32(K), -K), d: Dur = Dur(int64(K))) -> int64:  # tpyc: ok
    return p.n + d.ms


def main() -> None:
    print("forms", region(), region(Q(a=1)), Host.f(), Host.f(Host.A.B(5)))
    print("forms conv", conv(), conv(P(1, 1)), conv(d=Dur(1)))
