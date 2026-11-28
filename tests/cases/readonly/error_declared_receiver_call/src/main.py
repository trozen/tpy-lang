# Calling a readonly object `a(3)` runs its `__call__` as `a.__call__(3)`
# does: it must be declared readonly.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from tpy import int32, readonly


class Adder:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def __call__(self, n: int32) -> int32:
        return n + self.k


def use(a: readonly[Adder]) -> int32:
    return a(3)  # tpyc: error(/Cannot call non-readonly method '__call__' on readonly reference: 'Adder.__call__' is not declared readonly -- if it does not write self, mark it '@readonly', or annotate 'self: readonly\[Self\]' if it writes only through its parameters/)


print(use(Adder(1)))
