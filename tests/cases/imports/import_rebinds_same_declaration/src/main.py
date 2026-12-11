# An import binding the declaration a name already has, one binding no
# earlier name, and one whose `__all__` leaves the name out are not rebindings.
from tpy import int32
import bridge
from s import *


# The star import above binds D; this class rebinds it, which is not an import.
class D:
    def __init__(self) -> None:
        pass

    def v(self) -> int32:
        return 3


class C:
    def __init__(self) -> None:
        pass


from r import *  # tpyc: ok


def main() -> None:
    a = bridge.C()
    b = bridge.make()
    print("roundtrip", a.v(), b.v())
    print("class after star", D().v())
    print("all leaves C out", seven())


main()
