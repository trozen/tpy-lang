# Overload sets, `@dispatch` pairs and `@auto_readonly` twins a macro
# installs are linked from their quoted declarations, by a class macro and
# by a builder's record, and print as the written twin does (the builder
# record renders its variants differently: BUGS.md#builder-record-overload-render).
from typing import overload
from tpy import auto_readonly, dispatch, int32
from genmac import MakeDeclared, add_declared


@add_declared
class Declared:  # tpyc: ok
    def __init__(self) -> None:
        pass


# The written twin of what `add_declared` installs.
class DeclaredTwin:
    def __init__(self) -> None:
        pass

    @overload
    def pick(self, n: int32) -> int32: ...
    @overload
    def pick(self, n: str) -> str: ...
    def pick(self, n: int32 | str) -> int32 | str:
        return n

    @auto_readonly
    def both(self) -> int32:
        return 12

    @dispatch
    def twice(self, n: int32) -> int32:
        return n * 2

    @dispatch
    def twice(self, n: str) -> str:
        return n + n


def built() -> int32:
    m = MakeDeclared()
    n = m.build()  # tpyc: ok
    return n


def main() -> None:
    d = Declared()
    print("class_declared", d.pick(17), d.pick("ok"), d.both(), d.twice(4), d.twice("ab"))
    t = DeclaredTwin()
    print("twin_declared", t.pick(17), t.pick("ok"), t.both(), t.twice(4), t.twice("ab"))
    built()
