# A genexpr a macro passes as a keyword argument in a method: the module
# gets the header file (`part_kwarg_inl.hpp`) its frame lives in.
from typing import Iterable
from tpy import int32
from outmac import replace_body


def sink(xs: Iterable[int32]) -> int32:
    return sum(xs)


class Keyword:
    @replace_body(source="return sink(xs=(i for i in range(4)))")
    def total(self) -> int32:
        return 0


def main() -> None:
    print("kwarg_genexpr", Keyword().total())
