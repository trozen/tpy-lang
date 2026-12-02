# The other bindings that own no storage, first bound in a block: a nullable
# borrow tuple (call, field, None init, a scalar element), `y = x` off an
# `Own[Rec | None]` parameter, an annotation-only declaration; and the
# inverse, a constructor rvalue that keeps its own block slot.
from tpy import Own, int32
from fixtures import M, Rec, head


class Pairs:
    items: list[Rec]
    pair: tuple[Rec, Rec]

    def __init__(self) -> None:
        self.items = [Rec(1), Rec(2)]
        self.pair = (Rec(3), Rec(4))

    def both(self) -> tuple[Rec, Rec] | None:
        if len(self.items) >= 2:
            return (self.items[0], self.items[1])
        return None

    def counted(self) -> tuple[int32, Rec] | None:
        if self.items:
            return (len(self.items), self.items[0])
        return None


def tuple_call(ps: Pairs, k: int) -> None:
    if k > 0:
        p = ps.both()  # tpyc: ok
        if p is not None:
            p[0].n = 31
    print("tuple_call", ps.items[0].n, ps.items[1].n)


def tuple_scalar(ps: Pairs, k: int) -> None:
    if k > 0:
        # a bufferless scalar beside the pointer: the local holds nothing an
        # outer alias could outlive
        p = ps.counted()  # tpyc: ok
        if p is not None:
            p[1].n = p[0] + 40
    print("tuple_scalar", ps.items[0].n)


def tuple_field(ps: Pairs, k: int) -> None:
    if k > 0:
        p: tuple[Rec, Rec] | None = ps.pair  # tpyc: ok
        if p is not None:
            p[1].n = 32
    print("tuple_field", ps.pair[0].n, ps.pair[1].n)


def tuple_none(ps: Pairs, k: int) -> None:
    if k > 0:
        p: tuple[Rec, Rec] | None = None  # tpyc: ok
        p = ps.pair
        if p is not None:
            p[0].n = 33
    print("tuple_none", ps.pair[0].n, ps.pair[1].n)


# The param is only lifted, never consumed, so the warning is right here.
def own_param_lift(x: Own[Rec | None], k: int) -> None:  # tpyc: warning(/never consumed/)
    if k > 0:
        y = x  # tpyc: ok
        if y is not None:
            y.n += 1
            # the lift aliases the parameter: the write shows through x
            if x is not None:
                print("own_param_lift", y.n, x.n)
        else:
            print("own_param_lift none")


def annotation_only(m: M, k: int) -> None:
    if k > 0:
        h: Rec | None  # tpyc: ok
        h = m.first()
        if h is not None:
            h.n = 34
    print("annotation_only", head(m))


def ctor_in_block(k: int) -> None:
    if k > 0:
        # the constructor builds storage the block owns: a block slot
        hi: Rec | None = Rec(5)  # tpyc: ok
        if hi is not None:
            hi.n += 1
            print("ctor_in_block", hi.n)


def main() -> None:
    tuple_call(Pairs(), 1)
    tuple_scalar(Pairs(), 1)
    tuple_field(Pairs(), 1)
    tuple_none(Pairs(), 1)
    own_param_lift(Rec(7), 1)
    own_param_lift(None, 1)
    annotation_only(M(), 1)
    ctor_in_block(1)
