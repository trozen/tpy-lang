# `pop(k, z)` with a live named Optional default over a class: the default
# is copied into the `Own[P | None]` slot (warned), `z` keeps its object.
from tpy import int32


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def main() -> None:
    d: dict[str, P | None] = {"a": P(1)}
    z: P | None = P(2)
    o = d.pop("q", z)  # tpyc: warning(/copies P into owned storage/)
    if o is not None and z is not None:
        print(o.n, z.n)


main()
