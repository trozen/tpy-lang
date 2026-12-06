# keys() of a readonly dict lends its keys readonly, as iterating the dict
# itself does: a method not declared @readonly is refused on them.
from __future__ import annotations
from tpy import readonly


class K:
    def __init__(self, n: int) -> None:
        self.n = n

    def val(self) -> int:
        return self.n

    def __hash__(self) -> int:
        return hash(self.n)

    def __eq__(self, o: K) -> bool:
        return self.n == o.n


def show(d: readonly[dict[K, str]]) -> None:
    for k in d.keys():
        print(k.val())  # tpyc: error(/'K.val' is not declared readonly -- if it does not write self, mark it '@readonly'/)


def main() -> None:
    show({K(1): "a"})


main()
