# A consuming __bool__ (`self: Own[Self]`): the truth test is the explicit
# consuming call, so a field it would consume is refused as `h.t.__bool__()`
# (docs/LANGUAGE_FEATURES.md "The truth test").
from typing import Self
from tpy import Own


class Tok:
    def __init__(self, v: bool) -> None:
        self.v = v

    def __bool__(self: Own[Self]) -> bool:
        return self.v


class Holder:
    t: Tok

    def __init__(self) -> None:
        self.t = Tok(True)


def test(h: Holder) -> int:
    # the subject: `if h.t:` would move the field out
    if h.t:  # tpyc: error(/consuming method '__bool__' on a field/)
        return 1
    return 0


def main() -> None:
    print(test(Holder()))


main()
