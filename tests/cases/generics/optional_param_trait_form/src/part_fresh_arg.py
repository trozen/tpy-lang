# A fresh `Own[X | None]` call result passed straight to a generic
# `T | None` parameter is held for the call and lent in the parameter's
# form, as the concrete `C | None` parameter's argument is: from a concrete
# and a generic source, at a free function and a method, mutable and
# readonly; a `bool` holding False (an engaged Optional, not None) and a
# `@nocopy` payload, which a silent copy would not compile for.
from tpy import Own, copy, int32, nocopy, readonly

from fixtures import C


@nocopy
class N:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __str__(self) -> str:
        return f"N({self.n})"


def show[T](x: T | None) -> str:
    if x is None:
        return "None"
    return str(x)


def show_ro[T](x: readonly[T] | None) -> str:
    if x is None:
        return "None"
    return str(x)


def show_c(x: C | None) -> str:
    return "None" if x is None else str(x)


class Shower:
    def show[T](self, x: T | None) -> str:
        if x is None:
            return "None"
        return str(x)


def mk_c(x: C, keep: bool) -> Own[C | None]:
    if keep:
        return copy(x)
    return None


def mk[T](x: T, keep: bool) -> Own[T | None]:
    if keep:
        return copy(x)
    return None


def mk_b(x: bool, keep: bool) -> Own[bool | None]:
    if keep:
        return x
    return None


def mk_n(keep: bool) -> Own[N | None]:
    if keep:
        return N(4)
    return None


def mk_ro[T](x: T) -> Own[readonly[T] | None]:
    return copy(x)


def mk_ro_c(x: C) -> Own[readonly[C] | None]:
    return copy(x)


# A generic source in a generic body: the parameter's form is the
# instantiation's.
def from_generic[T](x: T) -> str:
    return show(mk(x, True)) + " " + show(mk(x, False))  # tpyc: ok


# The method twin.
def from_generic_method[T](x: T) -> str:
    return Shower().show(mk(x, True))  # tpyc: ok


# The readonly payload.
def from_generic_ro[T](x: T) -> str:
    return show_ro(mk_ro(x))  # tpyc: ok


def main() -> None:
    c = C(5)
    # A concrete source at the generic parameter, and its concrete twin.
    print("fresh_arg concrete", show(mk_c(c, True)), show(mk_c(c, False)),  # tpyc: ok
          show_c(mk_c(c, True)))
    print("fresh_arg method", Shower().show(mk_c(c, True)))  # tpyc: ok
    print("fresh_arg generic", from_generic(c), from_generic(7),
          from_generic("s"))
    print("fresh_arg generic method", from_generic_method(c),
          from_generic_method(int32(8)))
    print("fresh_arg readonly", from_generic_ro(c), from_generic_ro(9),
          show_ro(mk_ro_c(c)))
    # False is a value, not None: from a generic and a concrete source.
    print("fresh_arg bool", from_generic(False),
          show(mk_b(False, True)), show(mk_b(False, False)))  # tpyc: ok
    # The @nocopy payload is lent, never copied.
    print("fresh_arg nocopy", show(mk_n(True)), show(mk_n(False)))  # tpyc: ok
