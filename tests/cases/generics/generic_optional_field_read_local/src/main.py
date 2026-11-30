# A `T | None` local bound from a temporary's `T | None` field read holds the
# value in storage of its own (the local itself at a value `T`, a slot the
# local points into at a reference one), never the destroyed temporary.
from tpy import int32


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


class Keep[T]:
    v: T | None

    def __init__(self, v: T | None) -> None:
        self.v = v  # tpyc: warning(/may copy T \| None into field/)


def local_field[T](o: T | None) -> bool:
    p: T | None = Keep[T](o).v  # the field read of a temporary  # tpyc: ok
    return p is None


def main() -> None:
    q: P | None = P(4)
    no: P | None = None
    # a value `T` and a class `T` (the pointer form)
    print(local_field(3), local_field(q), local_field(no))


main()
