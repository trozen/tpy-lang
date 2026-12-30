# An owned readonly Optional is refused at a field: its copy would give no warning
# (BUGS.md#owned-optional-field-store-copies-unwarned).
from tpy import Own, int32, readonly


class Box:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Holder:
    b: Box | None

    def __init__(self) -> None:
        self.b = None


def store(h: Holder, x: Own[readonly[Box]] | None) -> None:
    h.b = x  # tpyc: error(/expected Box \| None, got Own\[readonly\[Box\]\] \| None/)
    print(x is None)


def main() -> None:
    store(Holder(), Box(1))


main()
