# A `super().__init__` message containing a WALRUS: the initializer list has
# no flush point for the variable it binds, even when the read of it is
# ordered after the store (a conditional's arm after its test).
from tpy import int32


class Tagged(Exception):
    n: int32

    def __init__(self, n: int32) -> None:  # tpyc: error(/ctor\.base_init/)
        # The named expression binds in the message's test, read by its arm.
        super().__init__(str(m) if (m := n + 1) > 0 else "x")
        self.n = n


def main() -> None:
    try:
        raise Tagged(5)
    except Tagged as e:
        print(e.n)


main()
