# A call of an INT type parameter's name calls no module function of that
# name (CPython: TypeError, a type parameter is not callable).
def N() -> int:
    return 99


class Box[N: int]:
    def f(self) -> int:
        return N()  # tpyc: error(/'N' is a type parameter here, not a value/)


def main() -> None:
    print(Box[3]().f())


main()
