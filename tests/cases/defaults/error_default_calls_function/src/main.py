# A default computed at each call may only construct a value type from
# constants and `Final` names: calling a function inside the constructor's
# argument is refused (CPython would run it once, at the def;
# LANGUAGE_FEATURES "Default parameter and field values").
from tpy import ValueType, int64


class Dur(ValueType):
    ms: int64

    def __init__(self, ms: int64) -> None:
        self.ms = ms


def get_step() -> int64:
    return 4


def wait(d: Dur = Dur(get_step())) -> int64:  # tpyc: error(/Default parameter value calls 'get_step'; a default may only use constants, Final names and value-type constructors of them; pass the value at each call/)
    return d.ms


def main() -> None:
    print(wait())


main()
