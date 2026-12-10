# A `with` target writing a local a sibling arm declares stores the entered
# value as it is: an int32 `__enter__` result into the declared float would
# need a conversion the with-statement has no place for yet, so it is
# refused -- a current limitation, BUGS.md#with-existing-scalar-target-rejected.
from tpy import int32


class Gate:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v

    def __enter__(self) -> int32:
        return self.v

    def __exit__(self, et: None, ev: None, tb: None) -> None:
        pass


def f(c: bool, g: Gate) -> None:
    if c:
        with g as x:  # tpyc: error(/`__enter__` returns int32, which 'x' \(float\) takes only through a conversion the with-statement cannot apply/)
            x = 1.5
            print(x)
        return
    else:
        x: float = 2.5
        print(x)
        return


f(True, Gate(7))
