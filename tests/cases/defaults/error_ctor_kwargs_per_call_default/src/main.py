# A constructor taking a `**kwargs` region cannot have a default computed
# at each call: its zero-argument C++ constructor would have to pass the
# region. A documented restriction: docs/LANGUAGE_FEATURES.md "Default
# parameter and field values".
from typing import TypedDict, Unpack
from tpy import ValueType, int32


class Seed(ValueType):
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


class Opts(TypedDict, total=False):
    a: int32


class C:
    n: int32

    def __init__(self, n: Seed = Seed(17), **kw: Unpack[Opts]) -> None:  # tpyc: error(/Parameter 'n' of 'C.__init__' has a default computed at each call, which a constructor taking '\*\*kw' cannot have; give 'n' a constant default/)
        self.n = n.v + kw.get("a", 0)


def main() -> None:
    print(C(a=1).n)


main()
