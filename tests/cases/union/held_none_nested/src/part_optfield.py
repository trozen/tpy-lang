# An optional field of an imported recursive alias with no None alternative
# is None only through the optional, so `v=None` is the optional's test.
from optq import PlainTree


class Holder:
    v: PlainTree | None

    def __init__(self) -> None:
        self.v = None


def state(h: Holder) -> str:
    match h:
        case Holder(v=None):  # tpyc: ok
            return "absent"
        case _:
            return "present"


def optfield_main() -> None:
    print("optional field", state(Holder()))
