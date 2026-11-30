# Error: copy() of a generic class with its own __del__ and no __copy__ is
# refused at the call, as copy() of the concrete class is.
from tpy import copy, int32


class G[T]:
    x: T

    def __init__(self, x: T) -> None:
        self.x = x

    def __del__(self) -> None:
        pass


def main() -> None:
    g = G[int32](1)
    h = copy(g)  # tpyc: error(/Cannot copy 'G\[int32\]': it defines __del__ and no __copy__ of its own/)
    print(g.x, h.x)


main()
