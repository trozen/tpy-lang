# A `@nocopy` object given to a TypedDict field while its name is still read:
# the located error every other owning place gives.
from typing import TypedDict
from tpy import int32, nocopy


@nocopy
class N:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


class D(TypedDict):
    n: N


def main() -> None:
    n = N(1)
    d = D(n=n)  # tpyc: error(/cannot copy non-copyable type 'N' into owned storage/)
    print(n.v, d["n"].v)


main()
