# A sibling private submodule's nested enum `Base.N` is not a member of this
# module's `Base`, though both modules collapse to the public name `tpkg`.
from tpy import int32

from tpkg._a import Base as Foreign


class Base:
    pass


class Box[N](Base):  # tpyc: ok
    def get(self, v: N) -> N:
        return v


def main() -> None:
    print("sibling private module:", Box[int32]().get(7))
