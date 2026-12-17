# An owned tuple whose @nocopy element is held readonly is not moved out at
# its last use into a tuple owning that element mutable: a readonly object
# is never moved out, and a @nocopy one cannot be copied
# (LANGUAGE_FEATURES.md "Readonly locals").
from tpy import Own, int32, nocopy, readonly


@nocopy
class N:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def sink(t: tuple[Own[N], int32]) -> None:
    print(t[0].v, t[1])


def f(t: tuple[Own[readonly[N]], int32]) -> None:
    sink(t)  # tpyc: error(/non-copyable type 'tuple\[Own\[readonly\[N\]\], int32\]' cannot be copied into 't'\. A readonly object is never moved out/)


f((N(1), 2))
