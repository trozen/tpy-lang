# A str field handed to a free function whose protocol parameter it writes
# through a member str has no C++ form for is refused, as the same call
# written as a method is: both read the callee's signature, not the call's
# record (which only a binding's literal reads)
# (BUGS.md#str-at-written-protocol-param-cxx-error).
from typing import Protocol


class HasUpper(Protocol):
    def upper(self) -> str: ...


class Holder:
    s: str

    def __init__(self, s: str) -> None:
        self.s = s


def free_check(x: HasUpper) -> bool:
    return x.upper() == "XX"


def main() -> None:
    h = Holder("xx")
    print(free_check(h.s))  # tpyc: error(/not yet supported by C\+\+ code generation/)


main()
