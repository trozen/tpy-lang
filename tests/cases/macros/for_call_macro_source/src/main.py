# A `for` over an expanded call (a call macro, 2-arg getattr) iterates what
# the expansion is: a fresh value, or existing storage the loop aliases.
from tpy import Own
from fresh_macro import m_id


class Dyn:
    raw: bytes

    def __init__(self) -> None:
        self.raw = b"ab"

    def __getattr__(self, name: str) -> bytes:
        return self.raw


class Q:
    def __init__(self, n: int) -> None:
        self.n = n


def mk() -> Own[list[Q]]:
    return [Q(1), Q(2)]


def main() -> None:
    # a macro expanding to a fresh list literal
    for k in m_id([1, 2]):  # tpyc: ok
        print("macro_fresh:", k)
    # user call macros, one nested, expanding to a fresh call
    for q in m_id(mk()):  # tpyc: ok
        q.n += 10
        print("macro_user:", q.n)
    for q in m_id(m_id(mk())):  # tpyc: ok
        print("macro_nested:", q.n)
    # a macro expanding to existing storage: the loop iterates `qs` itself,
    # so the writes land in it
    qs = [Q(1), Q(2)]
    for q in m_id(qs):  # tpyc: ok
        q.n += 10
    print("macro_storage:", qs[0].n, qs[1].n)
    # 2-arg getattr also expands in sema; its `__getattr__` returns a value
    d = Dyn()
    for c in getattr(d, "x"):  # tpyc: ok
        print("macro_getattr:", c)


main()
