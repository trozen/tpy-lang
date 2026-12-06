# A tuple parameter holding reference objects is refused at a rebind as its
# scalar twin is (docs/PITFALLS.md `tuple-equals-scalar`).
from tpy import int32


class Box:
    def __init__(self, n: int32) -> None:
        self.n = n


def param(t: tuple[Box, Box]) -> None:
    t = (Box(1), Box(2))  # tpyc: error(/Cannot reassign parameter 't' of type 'tuple\[Box, Box\]'; assign to a new local variable instead/)
    print(t[0].n, t[1].n)


param((Box(13), Box(14)))
