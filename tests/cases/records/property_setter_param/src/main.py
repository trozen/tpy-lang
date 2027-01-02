# A store to a property is the call of its setter: `h.b = x` hands `x` over as
# `h.put(x)` does. Each section writes through one name and reads the other.
from tpy import Own, Ptr, readonly
from fixtures import B
import part_types
import part_positions
import part_getter
import part_facts
import part_loops
import part_scopes
import part_consume
import part_generator
import part_subclass_init


class H:
    _b: B
    p: Ptr[readonly[B]]

    def __init__(self, b: Own[B], p: B) -> None:
        self._b = b
        self.p = p

    @property
    def lent(self) -> B:
        return self._b

    @lent.setter
    def lent(self, v: B) -> None:
        v.n += 10

    def put(self, v: B) -> None:
        v.n += 10

    @property
    def seen(self) -> B:
        return self._b

    @seen.setter
    def seen(self, v: readonly[B]) -> None:
        self.p = v

    @property
    def owned(self) -> B:
        return self._b

    @owned.setter
    def owned(self, v: Own[B]) -> None:
        self._b = v


def bare(h: H) -> None:
    x = B(1)
    h.lent = x  # tpyc: ok
    print("bare", x.n)
    h.put(x)
    print("method", x.n)
    h.lent = B(3)  # tpyc: ok


def frozen(h: H, r: readonly[B]) -> None:
    x = B(4)
    h.seen = x  # tpyc: ok
    x.n = 5
    print("readonly", h.p.n)
    # A readonly object is lent to a readonly parameter without a copy.
    h.seen = r  # tpyc: ok


def owned(h: H) -> None:
    x = B(7)
    # The last use of `x` moves it in.
    h.owned = x  # tpyc: ok
    h.owned.n += 1
    print("own", h.owned.n)
    h.owned = B(20)  # tpyc: ok
    h.owned.n += 1
    print("own fresh", h.owned.n)
    y = B(30)
    # `y` is read again: the setter gets a copy.
    h.owned = y  # tpyc: warning(/copies B into owned storage/)
    print("own copy", h.owned.n, y.n)


def owned_frozen(h: H, r: readonly[B]) -> None:
    # A readonly object cannot be given away: the setter gets a copy.
    h.owned = r  # tpyc: warning(/copies B into owned storage/)
    print("own readonly", h.owned.n, r.n)


def main() -> None:
    p = B(0)
    h = H(B(0), p)
    bare(h)
    r = B(6)
    frozen(h, r)
    r.n = 7
    print("readonly object", h.p.n)
    owned(h)
    owned_frozen(h, B(40))
    part_types.main()
    part_positions.main()
    part_getter.main()
    part_facts.main()
    part_loops.main()
    part_scopes.main()
    part_consume.main()
    part_generator.main()
    part_subclass_init.main()


main()

# Module level: the global itself is lent.
gb = B(1)
gh = H(B(0), gb)
gh.lent = gb  # tpyc: ok
print("module", gb.n)
