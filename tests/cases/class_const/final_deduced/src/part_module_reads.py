# A class constant reading a module Final reads the module's binding, as
# Python's class-body lookup does, even where the class's C++ scope has a
# member of the same name: an inherited constant, an enclosing class's, a
# later one of the same body, or an annotation-only field.
from typing import Final

from tpy import int32

K: Final = 1


class Base:
    K: Final = 5


class Inherits(Base):
    # Base.K is not in this body's scope: K is the module's.
    J: Final = K + 1  # tpyc: ok
    SPELLED: Final[int32] = K + 1  # tpyc: ok


class Outer:
    K: Final = 2

    class Inner:
        # A nested class body does not see the enclosing class's K.
        J: Final = K + 100  # tpyc: ok
        SPELLED: Final[int32] = K + 100  # tpyc: ok


class LaterShadow:
    # Before the body binds K, K is the module's.
    A: Final = K + 1  # tpyc: ok
    A_SPELLED: Final[int32] = K + 1  # tpyc: ok
    K: Final = 5
    B: Final[int32] = K + 1  # tpyc: ok


class FieldShadow:
    # An annotation-only field binds nothing in the class body.
    K: int32
    V: Final[int32] = K + 1  # tpyc: ok
    BARE: Final = K + 1  # tpyc: ok

    def __init__(self) -> None:
        self.K = 0


def main() -> None:
    print("module reads inherited:", Inherits.J, Inherits.SPELLED)
    print("module reads nested:", Outer.Inner.J, Outer.Inner.SPELLED)
    print("module reads later:", LaterShadow.A, LaterShadow.A_SPELLED,
          LaterShadow.B)
    print("module reads field:", FieldShadow.V, FieldShadow.BARE,
          FieldShadow().K)
