# A `Final` at an owned parameter, as a default and as the explicit argument:
# its value cannot change during the call, so both pass it as it is.
from typing import Final
from tpy import Own, StrView, int32
import part_classvar
import part_frames
import part_imported
import part_import_final

K: Final[str] = "hi"
N: Final[int32] = 7
# Not Final: `bump` rebinds it. Read bare here: read through its module it
# would get no snapshot (BUGS.md#module-var-read-no-snapshot).
M: int32 = 7


def bump() -> int32:
    global M
    M = 9
    return 0


# Free function: the default is the Final itself. An `Own[StrView]`
# parameter is not read here (BUGS.md#own-view-param-read-rejects).
def own_view(x: Own[StrView] = K) -> None:  # tpyc: ok
    print("free-view")


def own_int(x: Own[int32] = N) -> None:  # tpyc: ok
    print("free-int", x)


class Limits:
    LOW: Final[int32] = 4


class A:
    # Method: the same defaults.
    def own_view(self, x: Own[StrView] = K) -> None:  # tpyc: ok
        print("method-view")

    def own_int(self, x: Own[int32] = N) -> None:  # tpyc: ok
        print("method-int", x)

    # A class's Final constant as the default.
    def own_const(self, x: Own[int32] = Limits.LOW) -> None:  # tpyc: ok
        print("class-const", x)


class C:
    # Constructor: the default beside `C(N)`.
    def __init__(self, x: Own[int32] = N) -> None:  # tpyc: ok
        self.x = x


def take(x: Own[int32], y: int32) -> int32:
    return x + y


def main() -> None:
    # Each default beside its explicit twin.
    own_view()
    own_view(K)  # tpyc: ok
    own_int()
    own_int(N)  # tpyc: ok
    a = A()
    a.own_view()
    a.own_view(K)  # tpyc: ok
    a.own_int()
    a.own_int(N)  # tpyc: ok
    a.own_const()
    a.own_const(Limits.LOW)  # tpyc: ok
    print("ctor", C().x, C(N).x)  # tpyc: ok
    # Control: the non-Final `M` is read before `bump()` rebinds it.
    print("control", take(M, bump()), M)  # tpyc: ok


# Module level: the Final passes as it is, the default and the explicit call.
own_int()
own_int(N)  # tpyc: ok
main()
part_imported.main()
part_frames.main()
part_classvar.main()
part_import_final.main()
