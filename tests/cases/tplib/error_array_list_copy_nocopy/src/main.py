# An `ArrayList` copies its elements: storing one that is used later is
# refused at an element that cannot be copied.
from tpy import int32, nocopy
from tplib.array_list import ArrayList


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


def main() -> None:
    a: ArrayList[N, 2] = ArrayList()
    a.append(N(1))
    xs: list[ArrayList[N, 2]] = []
    xs.append(a)  # tpyc: error(/ArrayList\[N, 2\]/)
    print(len(a), len(xs))


main()
