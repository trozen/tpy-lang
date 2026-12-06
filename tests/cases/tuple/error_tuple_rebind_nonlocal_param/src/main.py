# A `nonlocal` rebind of a tuple parameter holding reference objects is
# refused as the scalar twin's is (BUGS.md#scalar-loop-var-rebind-rejects).
from tpy import int32


class Box:
    def __init__(self, n: int32) -> None:
        self.n = n


def nonlocal_param(t: tuple[Box, Box]) -> None:
    def reset() -> None:
        nonlocal t
        t = (Box(60), Box(61))  # tpyc: error(/Cannot reassign parameter 't' of type 'tuple\[Box, Box\]'; assign to a new local variable instead/)

    reset()
    print(t[0].n, t[1].n)


nonlocal_param((Box(13), Box(14)))
