# Error: copy() of a fresh value of a class with its own __del__ and no
# __copy__ is refused, as copy(mk()) of a @nocopy class is (it used to
# compile as a move of the fresh value).
from tpy import Own, copy


class Pinned:
    def __init__(self, v: int) -> None:
        self.v = v

    def __del__(self) -> None:
        pass


def mk() -> Own[Pinned]:
    return Pinned(1)


def main() -> None:
    q = copy(mk())  # tpyc: error(/Cannot copy 'Pinned': it defines __del__ and no __copy__ of its own/)
    print(q.v)


main()
