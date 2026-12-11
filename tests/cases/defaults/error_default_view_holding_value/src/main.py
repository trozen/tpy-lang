# A default of a value type holding a view anywhere in it (here a field) is
# refused: the view would outlive the temporary it reads
# (LANGUAGE_FEATURES "Default parameter and field values").
from tpy import StrView, ValueType


class SV(ValueType):
    v: StrView

    def __init__(self, v: StrView) -> None:
        self.v = v


def f(x: SV = SV("abc")) -> None:  # tpyc: error(/'SV' holds a view, a pointer or a callable/)
    print(x.v)


def main() -> None:
    f()


main()
