# A truth test of a readonly value runs its `__bool__`; one declared
# @readonly(False) does not run on a readonly receiver.
# Rule: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from tpy import int32, readonly


class Flag:
    hits: int32

    def __init__(self) -> None:
        self.hits = 0

    @readonly(False)
    def __bool__(self) -> bool:
        self.hits += 1
        return True


def check(f: readonly[Flag]) -> int32:
    if f:  # tpyc: error(/Cannot call non-readonly method '__bool__' on readonly reference: 'Flag.__bool__' is declared @readonly\(False\), so it does not run on a readonly receiver/)
        return 1
    return 0


print(check(Flag()))
