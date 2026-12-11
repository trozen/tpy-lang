# A field's default is a constant; one computed at each construction is
# refused (LANGUAGE_FEATURES "Default parameter and field values").
from tpy import int64


def calls() -> int64:
    return 3


class C:
    n: int64 = calls() + 1  # tpyc: error(/Default field value must be a constant expression .*; compute it in '__init__'/)

    def __init__(self) -> None:
        pass


def main() -> None:
    print(C().n)


main()
