# A default on a protocol method's receiver is refused, as on a class method
# (the protocol parser is a separate check site;
# BUGS.md#receiver-default-refused).
from typing import Protocol
from tpy import int32


class P(Protocol):
    def get(self=None) -> int32: ...  # tpyc: error(/TPy does not support a default value for `self`/)


class C:
    def get(self) -> int32:
        return 7


def use(p: P) -> int32:
    return p.get()


def main() -> None:
    print(use(C()))


main()
