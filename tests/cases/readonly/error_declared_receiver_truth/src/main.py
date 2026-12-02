# A truth dunder reads its object: a `__bool__` or `__len__` the truth test
# can call is never declared @readonly(False) -- the state change belongs in
# a named method. Rule: docs/LANGUAGE_FEATURES.md "The truth test".
from tpy import int32, readonly


class Flag:
    hits: int32

    def __init__(self) -> None:
        self.hits = 0

    @readonly(False)
    def __bool__(self) -> bool:  # tpyc: error(/__bool__ must not modify the object: __bool__ and __len__ are always readonly; move the state change into a named method/)
        self.hits += 1
        return True


def check(f: readonly[Flag]) -> int32:
    if f:
        return 1
    return 0


print(check(Flag()))
