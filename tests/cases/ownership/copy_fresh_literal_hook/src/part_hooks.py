# Where a hook runs, and what runs before it: a membership needle builds its
# record in place, a class runs a field's `__copy__`, a dict literal
# builds beside a value whose copy runs a hook, and a ctor field init
# copies a lent Optional or a temporary once.
from tpy import Own, copy, int32, readonly

from fixtures import C


class K:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v

    def __copy__(self) -> Own["K"]:
        return K(self.v + 100)

    def __eq__(self, other: "K") -> bool:
        return self.v == other.v


class Wrap:
    c: C

    def __init__(self, c: Own[C]) -> None:
        self.c = c


class Bump:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v

    def __copy__(self) -> Own["Bump"]:
        return Bump(self.v)


# membership: the needle's new record is built in place, no hook run.
def member() -> None:
    xs = [(K(1), 2)]
    print("hooks member", (K(1), 2) in xs)  # tpyc: ok


# a field's hook: copy() of a new wrapper runs it once; a literal runs none.
def field_hook() -> None:
    w = copy(Wrap(C(1)))  # tpyc: ok
    w.c.v += 1
    ws = [Wrap(C(1))]  # tpyc: ok
    ws[0].c.v += 1
    print("hooks field", w.c.v, ws[0].c.v)


# a name key beside a value whose copy runs a hook (the readonly `p` is
# copied, warned, where CPython stores it; a key the hook changes is read
# after it, BUGS.md#dict-literal-name-key-read-after-value).
def key_copy(p: readonly[Bump]) -> None:
    k = 1
    d: dict[int32, tuple[Bump, int32]] = {k: (p, 1)}  # tpyc: warning(/copies Bump into owned storage/)
    print("hooks key copy", len(d), k in d)


class Holder:
    o: C | None

    def __init__(self, v: int32) -> None:
        self.o = C(v)

    def get(self) -> C | None:
        return self.o


def mko() -> Own[C | None]:
    return C(5)


class Snap:
    o: C | None
    t: C | None

    def __init__(self, h: Holder) -> None:
        # a lent Optional: the field copies it, once.
        self.o = copy(h.get())  # tpyc: ok
        # a temporary: copied once, as copy() copies one.
        self.t = copy(mko())  # tpyc: ok


def ctor_init() -> None:
    h = Holder(1)
    s = Snap(h)
    if s.o is not None and s.t is not None and h.o is not None:
        s.o.v += 1
        print("hooks ctor init", s.o.v, s.t.v, h.o.v)


def main() -> None:
    member()
    field_hook()
    key_copy(Bump(3))
    ctor_init()
