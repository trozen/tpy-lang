# A field that is never set is a placeholder, for which no `__del__` runs, wherever it is moved.
from tpy import *


class Ends:
    n: int32

    def __init__(self, n: int32 = 9) -> None:
        self.n = n

    def __del__(self) -> None:
        print("end", self.n)


class Unset:
    k: int32
    e: Ends

    def __init__(self, k: int32) -> None:  # tpyc: warning(/field 'e' is not initialized/)
        self.k = k


class Holder:
    u: Unset

    def __init__(self, u: Own[Unset]) -> None:
        self.u = u


def made(k: int32) -> Own[Unset]:
    u = Unset(k)
    print("unset", u.k)
    return u


def placeholder() -> None:
    # Moved into the field, then replaced there by another one, and that ends with `h`.
    h = Holder(made(1))
    print("unset", h.u.k)
    h.u = Unset(2)
    print("unset", h.u.k)
    # One that is set where it is, and ends.
    h.u.e = Ends(3)
    print("unset", h.u.e.n)
