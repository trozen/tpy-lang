# The default's callee is the class body's static method, which a default
# may not call (LANGUAGE_FEATURES "Default parameter and field values").
from tpy import int32, int64


class C:
    def __init__(self) -> None:
        pass

    @staticmethod
    def int64(v: int32) -> int64:
        return int64(v + 100)

    def method(self, x: int64 = int64(7), y: int32 = 0) -> int64:  # tpyc: error(/Default parameter value calls 'int64'/)
        return x * 10 + y


def main() -> None:
    c = C()
    print(c.method(y=9), c.method())


main()
