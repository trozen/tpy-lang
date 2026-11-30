# Error: a class with its own `__del__` and no `__copy__` has no copy, so
# `copy()` of it is refused at the call.
from tpy import copy


class Pinned:
    def __init__(self, v: int) -> None:
        self.v = v

    def __del__(self) -> None:
        pass


def main() -> None:
    p = Pinned(1)
    q = copy(p)  # tpyc: error(/Cannot copy 'Pinned': it defines __del__ and no __copy__ of its own/)
    q.v = 2
    print(p.v, q.v)


main()
