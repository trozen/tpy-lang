# A raised exception is copied, so an exception class must be copyable
# (docs/EXCEPTION_DESIGN.md "Copy-Constructibility Constraint"): one
# declared @nocopy is refused.
from tpy import nocopy


@nocopy
class Unique(Exception):  # tpyc: error(/Exception class 'Unique' cannot be copied: it is declared @nocopy; exceptions must be copyable/)
    pass


def main() -> None:
    try:
        raise Unique("x")
    except Unique:
        print("caught")


main()
