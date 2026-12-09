# A default building the wrapper of a recursive alias declared in the SAME
# module: the wrapper follows the module's records and prototypes, so no C++
# default argument spells it and every call fills it as its explicit twin.
from typing import Final
from tpy import int32, readonly

type L = str | list[L]
type Tr = int32 | list[Tr]


def show(x: readonly[L]) -> str:
    if isinstance(x, str):
        return x
    return "list"


class G[T]:
    V: Final[str] = "lgv"

    # The subject: a generic class's own constant as the default.
    def m(self, a: T, x: readonly[L] = V) -> str:
        return show(x)


class D:
    V: Final[str] = "ldv"

    # The subject: a non-generic class's own constant as the default.
    def m(self, x: readonly[L] = V) -> str:
        return show(x)

    def inner(self) -> str:
        return self.m()  # tpyc: ok

    # The subject: a member-value literal at a mutable alias parameter.
    def tdef(self, t: Tr = 5) -> int32:
        if isinstance(t, list):
            return -1
        return t

    # The subject: static and class method defaults.
    @staticmethod
    def sm(x: readonly[L] = "lds") -> str:
        return show(x)

    @classmethod
    def cm(cls, x: readonly[L] = V) -> str:
        return show(x)


# The subject: a literal default at a generic free function.
def g[T](a: T, x: readonly[L] = "lgf") -> str:
    return show(x)


def main() -> None:
    gi = G[int32]()
    print("same-module generic class", gi.m(0), gi.m(0, gi.V))  # tpyc: ok
    d = D()
    print("same-module plain class", d.m(), d.inner(), d.m(D.V))  # tpyc: ok
    print("same-module mutable alias", d.tdef(), d.tdef(7))  # tpyc: ok
    print("same-module static/class", D.sm(), d.sm(), D.cm(), d.cm())  # tpyc: ok
    print("same-module generic fn", g(1), g("s"), g(1, "lgf"))  # tpyc: ok
