# A readonly object of a class that cannot be copied has no copy to store.
# Rule: docs/LANGUAGE_FEATURES.md "Storing a readonly object into a field".
from tpy import int32, nocopy, readonly


@nocopy
class Token:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Holder:
    t: Token

    def __init__(self) -> None:
        self.t = Token(0)


def store(h: Holder, x: readonly[Token]) -> None:
    h.t = x  # tpyc: error(/cannot copy non-copyable type 'Token' into field/)


def main() -> None:
    store(Holder(), Token(1))


main()
