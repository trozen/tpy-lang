# A value-type default runs at each call or construction that omits it
# (CPython runs it once, at the def): a counting constructor runs per call,
# and a class's default-constructed field runs its constructor's default.
from tpy import ValueType, int64

built: int64 = 0


class Tick(ValueType):
    n: int64

    def __init__(self, n: int64) -> None:
        global built
        built += 1
        self.n = n


# The constructor runs at each call omitting `t`.
def use(t: Tick = Tick(5)) -> int64:  # tpyc: ok
    return t.n


class Ticked(ValueType):
    t: Tick

    def __init__(self, t: Tick = Tick(3)) -> None:  # tpyc: ok
        self.t = t


class Wrap:
    # never assigned: default-constructed, which runs `Ticked`'s default
    k: Ticked

    def __init__(self) -> None:  # tpyc: warning(/field 'k' is not initialized/)
        pass


def main() -> None:
    print("use", use(), use(), use(Tick(1)))
    print("built", built)
    before = built
    w = Wrap()
    print("uninitialized", w.k.t.n, built - before)


main()
