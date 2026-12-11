# A default may construct a value type from constants, but may not call a
# static method that builds one (LANGUAGE_FEATURES "Default parameter and
# field values"): CPython would run it once, at the def.
from tpy import ValueType, int64


class Pt(ValueType):
    x: int64

    def __init__(self, x: int64) -> None:
        self.x = x

    @staticmethod
    def make() -> 'Pt':
        return Pt(3)


def at(p: Pt = Pt.make()) -> int64:  # tpyc: error(/Default parameter value calls 'Pt.make'; a default may only use constants/)
    return p.x


def main() -> None:
    print(at())


main()
