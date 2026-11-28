# `@pure` wins over a receiver-only `self: auto_readonly[Self]`, as it does
# over `self: readonly[Self]` and beside `@auto_readonly`: every operand is
# readonly, so the body cannot write a parameter.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from typing import Protocol, Self
from tpy import auto_readonly, int32, pure, readonly


class Reader(Protocol):
    @readonly
    def inspect(self, o: list[int32]) -> int32: ...


class Adapter:
    def __init__(self) -> None:
        pass

    @pure
    def inspect(self: auto_readonly[Self], o: list[int32]) -> int32:
        o.append(99)  # tpyc: error(/Cannot call non-readonly method 'append' on readonly reference/)
        return len(o)


def use(r: readonly[Reader], xs: list[int32]) -> int32:
    return r.inspect(xs)


def main() -> None:
    xs: list[int32] = [1, 2]
    print(use(Adapter(), xs), len(xs))


main()
