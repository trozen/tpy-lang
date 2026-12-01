# A raised exception is copied, so an exception class must be copyable
# (docs/EXCEPTION_DESIGN.md "Copy-Constructibility Constraint"): one
# whose base is non-copyable through its type argument is refused.
from tpy import nocopy


@nocopy
class Res:
    def __init__(self, v: int) -> None:
        self.v = v


class Carrier[T](Exception):
    pass


class Carried(Carrier[Res]):  # tpyc: error(/Exception class 'Carried' cannot be copied: base 'Carrier\[Res\]' is non-copyable; exceptions must be copyable/)
    pass


def main() -> None:
    try:
        raise Carried("x")
    except Carried:
        print("caught")


main()
