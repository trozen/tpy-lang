# A generic class's `T | None` field at `T = None` holds `None | None`, which
# a read cannot tell from a value: `h.v is None` would be False
# (BUGS.md#runtime-value-type-disagrees).


class Holder[T]:
    v: T | None

    def __init__(self, v: T) -> None:
        self.v = v  # tpyc: warning(/may copy T into field/)


def check[T](x: T) -> bool:
    return Holder[T](x).v is None


def main() -> None:
    print(check(None))  # the field read at `T = None`  # tpyc: error(/'Holder' does not yet support `T = None` for its `T \| None` field 'v'/)


main()
