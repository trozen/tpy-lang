# A view-returning call over a TEMPORARY: the head keeps the fresh receiver or
# argument the view points into until the loop ends (`::tpy::String __tmp_N`,
# `L __tmp_N`), so the loop reads live storage.
from tpy import int32, Own, Span, String, StrView, readonly
from fixtures import L, Rec, mk, trim_view


class Trim:
    def trim_view(self, x: String) -> StrView:
        return x.strip()


class Pairs:
    ts: list[tuple[Rec, int32]]

    def __init__(self) -> None:
        self.ts = [(Rec(3), 4), (Rec(5), 6)]

    def view(self) -> Span[readonly[tuple[Rec, int32]]]:
        return self.ts


class Opts:
    base: int32

    def __init__(self, b: int32) -> None:
        self.base = b

    @readonly
    def make_list(self) -> Own[list[Rec | None]]:
        out: list[Rec | None] = [Rec(self.base), None]
        return out


def opt_sum(m: readonly[Opts]) -> int32:
    t = 0
    # a FRESH list off a readonly receiver: its elements are not const
    for v in m.make_list():  # tpyc: ok
        x = v
        if x is not None:
            x.n += 1
            t += x.n
    return t


def ro_tup_view(xs: list[tuple[Rec, int32]]) -> Span[readonly[tuple[Rec, int32]]]:
    return xs


def main() -> None:
    t = 0
    # temporary receiver: a constructor and a factory call
    for x in L(5).items():  # tpyc: ok
        t += x
    for x in mk(4).items():  # tpyc: ok
        t += x
    print("temp_recv:", t)
    l = L()
    t = 0
    # temporary argument the result views
    for x in l.window(mk(4)):  # tpyc: ok
        t += x
    print("temp_arg:", t)
    s: String = "   abcdefghijklmnopqrstuvwxyz0123456789   "
    n = 0
    # `.strip()` on a temporary String receiver
    for c in (s + "  ").strip():  # tpyc: ok
        n += 1
    # a temporary String argument whose buffer the method's result views
    for c in Trim().trim_view(s + "  "):  # tpyc: ok
        n += 1
    # ... and the free-function twin
    for c in trim_view(s + "  "):  # tpyc: ok
        n += 1
    print("strip:", n)
    ps = Pairs()
    t = 0
    # a readonly tuple span unpacked in the body, method and free function
    for pair in ps.view():  # tpyc: ok
        a, b = pair
        t += a.n + b
    for pair in ro_tup_view(ps.ts):  # tpyc: ok
        a, b = pair
        t += a.n + b
    print("ro_tuple:", t)
    print("opt_list:", opt_sum(Opts(7)))
