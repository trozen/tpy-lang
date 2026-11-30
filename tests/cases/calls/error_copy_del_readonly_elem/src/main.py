# Error: copy() of a readonly list's readonly element whose class has its own
# __del__ and no __copy__ is refused at the call, as copy() of the class itself is.
from tpy import Own, copy, readonly


class Pinned:
    def __init__(self, v: int) -> None:
        self.v = v

    def __del__(self) -> None:
        pass


def dup(xs: readonly[list[readonly[Pinned]]]) -> Own[Pinned]:
    return copy(xs[0])  # tpyc: error(/Cannot copy 'Pinned': it defines __del__ and no __copy__ of its own/)


def main() -> None:
    xs = [Pinned(1)]
    print(dup(xs).v)


main()
