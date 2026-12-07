# A class type parameter named like an inherited member is refused: in C++ the
# member would hide the parameter (docs/LANGUAGE_FEATURES.md Generic Classes,
# BUGS.md#int-tparam-hidden-by-inherited-member).
from tpy import int32


class Base:
    N: int32

    def __init__(self) -> None:
        self.N = 41


# The type parameter N collides with the field Base.N it inherits.
class Box[N: int](Base):  # tpyc: error(/has the name of the member 'Base.N'/)
    def get(self) -> int32:
        return N


def main() -> None:
    print(Box[7]().get())


main()
