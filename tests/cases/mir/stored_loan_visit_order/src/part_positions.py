# The positions a loop temporary rebuilt while a holder still refers to the
# previous record lowers in: a method, a constructor, an accumulator call, a
# temporary receiver, a branch-only alias; and the temporaries that never
# outlive their statement (a `while` condition's, a straight-line one's).
# Every loop or branch that would dangle runs with its condition false.
from tpy import StrView, int32
from fixtures import Tok, ident, pick, set_v


class Rec:
    s: StrView

    def __init__(self, x: str) -> None:
        self.s = x

    def me(self) -> "Rec":
        return self


def set_rec(t: Rec, v: StrView) -> None:
    t.s = v


class Runner:
    n: int32

    def __init__(self, a: Tok, x: str, c: bool) -> None:  # tpyc: mir(conflict /store_escape/)
        # constructor: the overlap after the members are set
        self.n = 0
        buf = x + "!"
        h = a
        h2 = a
        while c:
            h2 = h
            h = ident(Tok(x))  # rebuilds the record h2 may still refer to  # tpyc: warning(/Result borrows from temporary/)
            set_v(a, h2.s)
            set_v(h, buf)

    # method: the same overlap in a method body
    def overlap(self, a: Tok, x: str, c: bool) -> None:  # tpyc: mir(conflict /store_escape/)
        buf = x + "!"
        h = a
        h2 = a
        while c:
            h2 = h
            h = ident(Tok(x))  # rebuilds the record h2 may still refer to  # tpyc: warning(/Result borrows from temporary/)
            set_v(a, h2.s)
            set_v(h, buf)
        print("method", len(a.s))


# accumulator: the holder is passed to the call that rebuilds the temporary
def accumulate(a: Tok, x: str, n: int) -> None:  # tpyc: mir(conflict /scope_end/) mir_summary(known)
    h = a
    i = 0
    while i < n:
        h = pick(h, Tok(x))  # h may refer to last pass's record here  # tpyc: warning(/Result borrows from temporary/)
        i += 1
    print("accumulate", len(h.s))


# alias taken on one branch only: still a holder of the older record
def branch_alias(a: Tok, x: str, c: bool) -> None:  # tpyc: mir(conflict /scope_end/) mir_summary(known)
    h = a
    h2 = a
    while c:
        if c:
            h2 = a
        else:
            h2 = h
        h = ident(Tok(x))  # tpyc: warning(/Result borrows from temporary/)
        set_v(a, h2.s)
        c = False
    print("branch_alias", len(a.s))


# temporary receiver: the method returns the temporary it is called on
def temp_receiver(a: Rec, x: str, c: bool) -> None:  # tpyc: mir(conflict /store_escape/)
    buf = x + "!"
    h = a
    h2 = a
    while c:
        h2 = h
        h = Rec(x).me()  # rebuilds the record h2 may still refer to  # tpyc: warning(/Result borrows from temporary/)
        set_rec(a, h2.s)
        set_rec(h, buf)
    print("temp_receiver", len(a.s))


def check(t: Tok) -> bool:
    return len(t.s) > 100


# `while` condition temporary: it never outlives the test
def while_condition(x: str) -> None:  # tpyc: mir(covered)
    total = 0
    while check(Tok(x)):
        total += 1
    print("while_condition", total)


# short-circuit `while` condition temporary
def while_short_circuit(x: str, flag: bool) -> None:  # tpyc: mir(covered)
    total = 0
    while flag and check(Tok(x)):
        total += 1
    print("while_short_circuit", total)


# straight-line statement temporary: one record, no summary slot
def statement_temp(a: Tok, x: str, c: bool) -> None:  # tpyc: mir(conflict /scope_end/) mir_summary(known)
    h = a
    if c:
        h = ident(Tok(x))  # tpyc: warning(/Result borrows from temporary/)
        print(len(h.s))
    print("statement_temp", len(a.s))


def main() -> None:
    a = Tok("abc")
    r = Runner(a, "xy", False)
    r.overlap(a, "xy", False)
    accumulate(a, "xy", 0)
    branch_alias(a, "xy", False)
    temp_receiver(Rec("abc"), "xy", False)
    while_condition("xy")
    while_short_circuit("xy", True)
    statement_temp(a, "xy", False)
    print("constructor", r.n)
