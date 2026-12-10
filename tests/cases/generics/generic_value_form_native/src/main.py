# A generic ordering over a @native class picks the operator overload the bare
# operator picks: both operands are mutable, so the mutable `operator<` answers.
__tpy__ = {"includes": ["native_types.hpp"]}

from tpy.extern import native


@native("n::Item")
class Item:
    def __init__(self) -> None: ...
    def __lt__(self, other: "Item") -> bool: ...


def lt[T](a: T, b: T) -> bool:
    return a < b  # tpyc: ok


def main() -> None:
    a = Item()
    b = Item()
    print("lt/native_mutable/fn", lt(a, b))


main()
