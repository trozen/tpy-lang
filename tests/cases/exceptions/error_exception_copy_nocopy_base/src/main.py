# A raised exception is copied, so an exception class must be copyable
# (docs/EXCEPTION_DESIGN.md "Copy-Constructibility Constraint"): one
# whose base stores a type argument that is non-copyable is refused.
from tpy import Own, nocopy


@nocopy
class Res:
    def __init__(self, v: int) -> None:
        self.v = v


class Carrier[T](Exception):
    def __init__(self, held: Own[T]) -> None:
        self.held = held


class Carried(Carrier[Res]):  # tpyc: error(/Exception class 'Carried' cannot be copied: base 'Carrier\[Res\]' is non-copyable; exceptions must be copyable/)
    pass


def main() -> None:
    try:
        raise Carried(Res(1))
    except Carried:
        print("caught")


main()
