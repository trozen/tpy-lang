# An exception class whose generic base stores no `T` can be thrown at an
# argument that cannot be copied.
from tpy import int32, nocopy


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


class Carrier[T](Exception):
    code: int32

    def __init__(self, code: int32) -> None:
        super().__init__("carrier")
        self.code = code


class Failed(Carrier[N]):  # tpyc: ok
    def __init__(self, code: int32) -> None:
        super().__init__(code)


def main() -> None:
    try:
        raise Failed(3)
    except Failed as e:
        print("caught", e.code)


main()
