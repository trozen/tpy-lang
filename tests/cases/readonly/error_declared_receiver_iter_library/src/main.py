# A readonly list handed to iter() inside a `@readonly __iter__` is refused:
# iter() is a library function, so the remedy is a mutable value
# (BUGS.md#readonly-container-arg-refused-at-iterable-slot).
# Rule and idiom: docs/LANGUAGE_FEATURES.md "Const method auto-inference".
from typing import Iterator
from tpy import readonly


class Bag:
    items: list[str]

    def __init__(self) -> None:
        self.items = ["b", "a"]

    @readonly
    def __iter__(self) -> Iterator[str]:
        return iter(self.items)  # tpyc: error(/Cannot pass readonly\[list\[str\]\] as mutable Iterable\[str\] in argument 'object' -- 'iter' is a library function; pass a mutable value$/)


def main() -> None:
    for s in Bag():
        print(s)


main()
