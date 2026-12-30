# The nested enum `Base.N` of a sibling private module is not a member of this
# module's `Base`.
from tpy import int32

from tpkg._a import Base as Foreign


class Base:
    pass


class Box[N](Base):  # tpyc: ok
    def get(self, v: N) -> N:
        return v


def main() -> None:
    print("sibling private module:", Box[int32]().get(7))
