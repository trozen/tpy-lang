# Loops whose entry round the back edge comes from a call transfer, a whole
# record written through a holder, or a borrowed call result.
from fixtures import Outer, Tok, ident, setter


# free function: a call transfer into an object the holder may reach (seeded round the loop)
def through_transfer(a: Tok, add: bool, x: str, c: bool, d: bool) -> None:  # tpyc: mir(conflict /scope_end/)
    bad = a
    if add:
        local = Tok(x)
        bad = local
    p = a
    q = a
    while c:
        setter(q, x)  # transfers into an entry seeded only round the loop
        if d:
            print(len(p.s))
            q = bad
            continue
        p = bad
    print("through_transfer", len(p.s))


# free function: a whole record written through a holder (seeded round the loop)
def through_fill(a: Outer, add: bool, x: str, c: bool, d: bool) -> None:  # tpyc: mir(conflict /scope_end/)
    bad = a
    if add:
        local = Outer(x)
        bad = local
    p = a
    q = a
    while c:
        q.inner = Tok(x)  # fills an entry seeded only round the loop
        if d:
            print(len(p.inner.s))
            q = bad
            continue
        p = bad
    print("through_fill", len(p.inner.s))


# free function: a borrowed call result whose origin is seeded round the loop
def through_return(a: Tok, add: bool, x: str, c: bool, d: bool) -> None:  # tpyc: mir(conflict /scope_end/)
    bad = a
    if add:
        local = Tok(x)
        bad = local
    p = a
    q = a
    while c:
        r = ident(p)
        print(len(r.s))  # reads through a result whose origin is seeded only round the loop
        if d:
            q.s = x
            q = bad
            continue
        p = ident(bad)
    print("through_return", len(p.s))


def main() -> None:
    a = Tok("abc")
    o = Outer("hello")
    through_transfer(a, True, "xy", False, True)
    through_fill(o, True, "xy", False, True)
    through_return(a, True, "xy", False, True)
