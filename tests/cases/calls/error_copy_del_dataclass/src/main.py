# Error: copy() of a @dataclass with its own __del__ and no __copy__ is refused
# at the call, as copy() of a plain class with __del__ is.
from dataclasses import dataclass

from tpy import copy


@dataclass
class Pinned:
    v: int

    def __del__(self) -> None:
        pass


def main() -> None:
    p = Pinned(1)
    q = copy(p)  # tpyc: error(/Cannot copy 'Pinned': it defines __del__ and no __copy__ of its own/)
    q.v = 2
    print(p.v, q.v)


main()
