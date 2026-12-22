# A `with` manager read after the statement through its target moves into
# storage declared ahead of it: refused for @nomove ("Movability").
from tpy import int32, Own, nomove


@nomove
class P:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __enter__(self) -> "P":
        return self

    def __exit__(self, et, ev, tb) -> None:
        print("exit", self.n)


def mk(n: int32) -> Own[P]:
    return P(n)


def main() -> None:
    if len("a") > 0:
        with mk(3) as w:
            pass
    else:
        # Both arms move their manager; the else arm's is the one reported.
        with mk(4) as w:  # tpyc: error(/cannot move a P into the .with. manager's storage: P is not movable .marked @nomove./)
            pass
    print(w.n)


main()
