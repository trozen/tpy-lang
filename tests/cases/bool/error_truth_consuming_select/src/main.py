# A value `x or y` over a consuming __bool__ (`self: Own[Self]`) is refused:
# the select would yield the value its test took over
# (docs/LANGUAGE_FEATURES.md "The truth test").
from typing import Self
from tpy import Own


class Tok:
    def __init__(self, v: bool) -> None:
        self.v = v

    def __bool__(self: Own[Self]) -> bool:
        return self.v


def main() -> None:
    a = Tok(True)
    b = Tok(False)
    r = a or b  # tpyc: error(/consumes the value `or` yields/)
    print(r.v)


main()
