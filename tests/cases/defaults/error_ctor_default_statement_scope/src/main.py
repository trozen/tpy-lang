# An all-defaulted constructor whose per-call default needs a statement in
# C++ is refused (BUGS.md#ctor-default-statement-scope).
from tpy import ValueType, int64


class Dur(ValueType):
    ms: int64

    def __init__(self, ms: int64) -> None:
        self.ms = ms


class Box(ValueType):
    ok: bool

    def __init__(self, t: tuple[Dur | None, str] = (Dur(1), str(4))) -> None:  # tpyc: error(/at a constructor whose every parameter has a default/)
        self.ok = True


def main() -> None:
    # The refusal is the class's own: no call of `Box` is needed (a call
    # passing such a tuple does not lower yet either).
    print("main")


main()
