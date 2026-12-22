# A class holding storage that cannot move (an `UninitArrayStorage` field)
# bound in both arms of an if is refused, naming the field ("Movability").
from tpy import int32
from tpy.mem import UninitArrayStorage


class Pool:
    _s: UninitArrayStorage[str, 2]
    n: int32

    def __init__(self, n: int32) -> None:
        self._s = UninitArrayStorage[str, 2]()
        self.n = n


def f(c: bool) -> None:
    if c:
        z = Pool(1)
    else:
        z = Pool(2)  # tpyc: error(/cannot move a Pool into 'z' here: Pool is not movable/)
    print(z.n)


f(True)
