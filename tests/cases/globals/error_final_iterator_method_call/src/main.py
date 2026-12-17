# A constant may not call a method other than `__iter__` declared to return
# an Iterator (BUGS.md#constant-hasattr-iterator-call-refused).
from typing import Final, Iterator
from tpy import int32


class Values:
    def __init__(self) -> None:
        pass

    def items(self) -> Iterator[int32]:
        yield 1
        yield 2


# The subject: the method call inside a builtin's argument.
X: Final = sum(Values().items())  # tpyc: error(/Final variable 'X' requires a compile-time constant initializer/)
print(X)
