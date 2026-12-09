# A default is a compile-time constant (LANGUAGE_FEATURES "Default parameter
# and field values"): `int64(2.9)` folds to no int64, so it is refused.
from tpy import int64


class R:
    y: float = -int64(2.9)  # tpyc: error(/Default field value must be a constant expression/)

    def __init__(self) -> None:
        pass


def main() -> None:
    print(R().y)


main()
