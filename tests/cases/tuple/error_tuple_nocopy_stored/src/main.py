# A local tuple may point at an object that cannot be copied; storing the
# tuple while the object is still used would copy it.
from tpy import int32, nocopy


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


def main() -> None:
    n = N(1)
    t = (n, 1)
    ts: list[tuple[N, int32]] = []
    ts.append(t)  # tpyc: error(/cannot copy non-copyable type 'N' into owned storage/)
    print(n.k, len(ts))


main()
