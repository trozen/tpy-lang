# A parameter bounded by an owning iterable, passed on to another owning slot,
# where the element cannot be copied: the located error, though a copyable
# element is passed on in silence.
from typing import Iterable
from tpy import Own, int32, nocopy


@nocopy
class N:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def grab(ns: Iterable[Own[N]]) -> int32:
    t = 0
    for n in ns:
        t += n.v
    return t


def passed_on[J: Iterable[Own[N]]](ns: J) -> int32:
    return grab(ns)  # tpyc: error(/cannot copy non-copyable type 'N' into owned storage/)


def make() -> Own[list[N]]:
    return [N(1)]


def main() -> None:
    print(passed_on(make()))


main()
