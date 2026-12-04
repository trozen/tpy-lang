# A `for` over a sema-expanded call (a call macro, 2-arg getattr) whose
# expansion is a fresh value compiles; one that names existing storage is
# refused (macros/error_for_call_macro_source).
from dataclasses import dataclass, asdict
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


@dataclass
class Pt:
    a: int
    b: int


def main() -> None:
    p = Pt(1, 2)
    # call macro expanding to a fresh dict
    for k in asdict(p):  # tpyc: ok
        print("macro_fresh:", k)
    # user call macros, one nested, expanding to a fresh call
    for q in m_id(mk()):  # tpyc: ok
        q.n += 10
        print("macro_user:", q.n)
    for q in m_id(m_id(mk())):  # tpyc: ok
        print("macro_nested:", q.n)
    # 2-arg getattr also expands in sema; its `__getattr__` returns a value
    d = Dyn()
    for c in getattr(d, "x"):  # tpyc: ok
        print("macro_getattr:", c)


main()
