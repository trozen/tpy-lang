# A walrus on its way into a store makes the C++ copy even where both names are
# dead (BUGS.md#walrus-dead-names-copied): a `@nocopy` object is refused there.
from tpy import int32, nocopy


@nocopy
class N:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def main() -> None:
    ns: list[N] = []
    n = N(1)
    ns.append(q := n)  # tpyc: error(/cannot copy non-copyable type 'N' into owned storage/)
    print(ns[0].v)


main()
