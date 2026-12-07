# A class type parameter named like a nested enum of a base declared
# in another module is refused: in C++ the nested type would replace the
# parameter (BUGS.md#int-tparam-hidden-by-inherited-member).
from tpy import int32

from base import Base


class Box[T](Base):  # tpyc: error(/has the name of the member 'Base.T' it inherits/)
    def __init__(self, x: T) -> None:
        super().__init__()
        self.x = x


def main() -> None:
    print(Box[int32](7).x)


main()
