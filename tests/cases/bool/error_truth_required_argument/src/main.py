# A __bool__ that takes a required argument: the truth test is the explicit
# `x.__bool__()`, refused with that call's arity error.
from tpy import int32


class NeedsArg:
    def __bool__(self, number: int32) -> bool:
        return number > 0


def main() -> None:
    # the subject: `bool(x)` of a known type
    print(bool(NeedsArg()))  # tpyc: error(/'__bool__' expects 1 argument/)


main()
