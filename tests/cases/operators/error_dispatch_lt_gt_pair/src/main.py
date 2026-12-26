# int32 has both `__lt__` and `__gt__`, so a @dispatch pair over protocols
# asking for one each is ambiguous there.
from typing import Protocol, Self
from tpy import dispatch, int32, readonly


class HasLT(Protocol):
    @readonly
    def __lt__(self, o: Self) -> bool: ...


class HasGT(Protocol):
    @readonly
    def __gt__(self, o: Self) -> bool: ...


@dispatch
def which(x: HasLT) -> int32:
    return 1


@dispatch
def which(x: HasGT) -> int32:
    return 2


def main() -> None:
    x = 3
    print(which(x))  # tpyc: error(/Ambiguous overload for 'which'/)


main()
