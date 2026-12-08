# `**kw` forwarding passes the caller's TypedDict itself, where CPython
# builds a fresh dict, so a readonly one at a @readonly callee's `**kw`
# is still refused (BUGS.md#readonly-arg-at-whole-readonly-callee-refused).
from typing import TypedDict, Unpack
from tpy import readonly, int32


class P:
    def __init__(self, w: int32) -> None:
        self.w = w


class Kw(TypedDict):
    p: P
    n: int32


@readonly
def inner(**kw: Unpack[Kw]) -> int32:
    return kw["p"].w + kw["n"]


@readonly
def outer(**kw: Unpack[Kw]) -> int32:
    return inner(**kw)  # tpyc: error(/Cannot pass readonly\[Kw\] as mutable Kw in \*\*kwargs unpacking/)


def main() -> None:
    print(outer(p=P(1), n=2))


main()
