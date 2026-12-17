# A `global` declaration of a name a class's `N: int` also holds is refused in
# every body of the class (BUGS.md#global-names-type-param-refused).
from tpy import int32

N = 41


class Box[N: int]:
    x: int32

    def __init__(self) -> None:
        global N  # tpyc: error(/'N' is a type parameter of 'Box' here; `global N` cannot rebind it to the module's `N`/)
        self.x = N


def main() -> None:
    print(Box[3]().x)


main()
