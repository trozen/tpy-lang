# `self: readonly[Self]` on a protocol requirement with a writable parameter
# is refused without offering `@readonly`.
# Rule: docs/LANGUAGE_FEATURES.md "`self: readonly[Self]`".
from __future__ import annotations
from typing import Protocol, Self
from tpy import int32, readonly


class Writer(Protocol):
    def fill(self: readonly[Writer], out: list[int32]) -> None: ...  # tpyc: error(/is not supported on protocol methods yet \('fill' of 'Writer'\): a requirement that takes only its receiver readonly and its parameters writable cannot be declared on a protocol yet/)


class Impl:
    def __init__(self) -> None:
        pass

    def fill(self: readonly[Self], out: list[int32]) -> None:
        out.append(5)


def use(w: Writer, out: list[int32]) -> None:
    w.fill(out)


xs = [1]
use(Impl(), xs)
print(xs)
