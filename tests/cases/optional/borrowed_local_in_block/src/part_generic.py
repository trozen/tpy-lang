# A generic function body binding `g.first()` in a block, instantiated at a
# record and at an int, and the concrete `G[Rec]` call twin.
from tpy import Own
from fixtures import Rec


class G[V]:
    items: list[V]

    def __init__(self, v: Own[V]) -> None:
        self.items = [v]

    def first(self) -> V | None:
        if self.items:
            return self.items[0]
        return None


def generic_body[T](g: G[T], k: int) -> None:
    if k > 0:
        hi = g.first()  # tpyc: ok
        print("generic_body", hi is None)


def concrete(g: G[Rec], k: int) -> None:
    if k > 0:
        hi = g.first()  # tpyc: ok
        if hi is not None:
            hi.n = 21
    print("concrete", g.items[0].n)


def main() -> None:
    gr = G(Rec(4))
    generic_body(gr, 1)
    generic_body(G(42), 1)
    concrete(gr, 1)
