# A literal stored in a loop temporary is static storage, never a record a
# holder reaches through it: such a loop keeps no older record and stays
# known to its callers. Beside it, a holder read only before the rebuild,
# and a record written through a holder of the newest record.
from tpy import Own, StrView
from fixtures import Outer, Tok, ident, set_v


class Lit:
    s: StrView

    def __init__(self, s: StrView) -> None:
        self.s = s


def make_lit() -> Own[Lit]:
    return Lit("hello")


def set_lit(t: Lit, v: StrView) -> None:
    t.s = v


# a loop temporary whose view is a literal: no summary slot
def static_loop(a: Lit, x: str, n: int) -> int:  # tpyc: mir(covered) mir_summary(known)
    buf = x + "!"
    v: StrView = x
    i = 0
    while i < n:
        t = make_lit()  # stores the literal "hello"
        if i == 0:
            v = t.s
        elif i == 1:
            set_lit(t, buf)
            print(len(t.s))
        else:
            s_cur: StrView = t.s
            a.s = s_cur  # tpyc: mir_borrows(a.s, static)
        i += 1
    return len(v)


# its caller stays analyzed
def static_caller(x: str) -> int:  # tpyc: mir(covered) mir_summary(known)
    a = Lit(x)
    r = static_loop(a, x, 0)
    return r + len(a.s)


# the same with the view stored through a call
def static_through_call(a: Lit, x: str, n: int) -> int:  # tpyc: mir(covered)
    buf = x + "!"
    v: StrView = x
    i = 0
    while i < n:
        t = make_lit()
        if i == 0:
            v = t.s
        elif i == 1:
            set_lit(t, buf)
            print(len(t.s))
        else:
            set_lit(a, t.s)
        i += 1
    return len(v)


class Hello:
    s: StrView

    def __init__(self) -> None:
        self.s = "hello"


# a constructor storing the literal: the holder's view stays static
def static_ctor(x: str, n: int) -> int:  # tpyc: mir(covered)
    v: StrView = x
    total = 0
    i = 0
    while i < n:
        t = Hello()
        total += len(v)
        v = t.s
        i += 1
    return total + len(v)


# the holder is rebound on one branch only and read before the rebuild:
# the older record's view escapes, with no summary slot
def read_only_before(a: Tok, x: str, c: bool, d: bool) -> None:  # tpyc: mir(conflict /store_escape/)
    buf = x + "!"
    h = a
    while c:
        if d:
            h = ident(Tok(x))  # tpyc: warning(/Result borrows from temporary/)
            set_v(h, buf)
        set_v(a, h.s)  # last pass's record when d is false
    print("read_only_before", len(a.s))


def ident_o(o: Outer) -> Outer:
    return o


# a record written through the newest record's holder joins the older records' views
def fill_newest(a: Outer, x: str, c: bool) -> None:  # tpyc: mir(conflict /scope_end/)
    buf = x + "!"
    h = a
    h2 = a
    while c:
        h2 = h
        h = ident_o(Outer(x))  # tpyc: warning(/Result borrows from temporary/)
        h.inner = Tok(buf)  # keeps the x the new record stores
        print(len(h2.inner.s))
    print("fill_newest", len(a.inner.s))


def main() -> None:
    print("static_caller", static_caller("xy"))
    print("static_through_call", static_through_call(Lit("q"), "xy", 0))
    print("static_ctor", static_ctor("xy", 0))
    a = Tok("abc")
    read_only_before(a, "xy", False, True)
    fill_newest(Outer("abc"), "xy", False)
