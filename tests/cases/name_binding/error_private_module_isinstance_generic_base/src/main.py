# A check's type arguments come from the protocol the tested one extends, not
# from one of the same name: `Child` extends `_a.Src`, the parameter is `_b.Src`.
from typing import Protocol, runtime_checkable
from pkg._a import Src
from pkg._b import Src as SrcB


@runtime_checkable
class Child[T](Src[T], Protocol):
    def more(self) -> T: ...


def take(x: SrcB[str]) -> str:
    if isinstance(x, Child):  # tpyc: error(/requires 'Child' to inherit from 'Src'/)
        return "child"
    return "source"


def main() -> None:
    pass


main()
