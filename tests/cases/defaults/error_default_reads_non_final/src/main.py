# A constructor argument in a default reading a non-`Final` module variable
# is refused (LANGUAGE_FEATURES "Default parameter and field values").
from tpy import ValueType, int64

step: int64 = 3


class Dur(ValueType):
    ms: int64

    def __init__(self, ms: int64) -> None:
        self.ms = ms


def wait(d: Dur = Dur(step)) -> int64:  # tpyc: error(/Default parameter value reads 'step', which is not Final; a default may only use constants, Final names and value-type constructors of them; pass the value at each call/)
    return d.ms


def main() -> None:
    print(wait())


main()
