# The value is checked against the setter's parameter, not the getter's type.
# Rule: docs/LANGUAGE_FEATURES.md "A property STORE is the setter's call".
from tpy import int32


class B:
    n: int32

    def __init__(self) -> None:
        self.n = 0


class H:
    _b: B

    def __init__(self) -> None:
        self._b = B()

    @property
    def b(self) -> B:
        return self._b

    @b.setter
    def b(self, v: int32) -> None:
        self._b.n = v


def main() -> None:
    h = H()
    h.b = B()  # tpyc: error(/argument 'v'.*expected int32, got B/)


main()
