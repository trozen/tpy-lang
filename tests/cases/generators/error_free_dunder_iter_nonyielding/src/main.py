# A module-level `__iter__` is no method: its non-yielding Iterator return is refused, as any
# function's is (docs/LANGUAGE_FEATURES.md "A function that does not yield may not declare a
# static-protocol return").
from typing import Iterator
from tpy import int32


class Box:
    def __init__(self, n: int32) -> None:
        self.n = n


# The subject: a free `__iter__` that hands out another iterator.
def __iter__(self: Box) -> Iterator[int32]:  # tpyc: error(/Protocol type 'Iterator' cannot be used as a return type\. Only @dynamic protocols/)
    return iter(range(self.n))


def main() -> None:
    for x in __iter__(Box(2)):
        print(x)


main()
