# Loop temporaries rebuilt while a holder still refers to the previous pass's
# record: the slot stands for every pass's record (a summary slot), so MIR
# keeps the older records' views and reports where they escape, as it does
# when a straight-line body overwrites an object a holder still reaches.
# Every loop runs with its condition false: a pass would read a destroyed
# temporary.
from tpy import int32
from fixtures import Tok, ident, set_v


# while: `h2` still refers to last pass's record when `Tok(x)` is rebuilt
def overlap_while(a: Tok, x: str, c: bool) -> None:  # tpyc: mir(conflict /store_escape/) mir_summary(opaque /body's storage/)
    buf = x + "!"
    h = a
    h2 = a
    while c:
        h2 = h
        h = ident(Tok(x))  # rebuilds the record h2 may still refer to  # tpyc: warning(/Result borrows from temporary/)
        set_v(a, h2.s)  # a.s may view buf, which an older record stores  # tpyc: mir_borrows(a.s, a.s|buf|x)
        set_v(h, buf)
    print("overlap_while", len(a.s))


# for: the same over a range
def overlap_for(a: Tok, x: str, n: int32) -> None:  # tpyc: mir(conflict /store_escape/)
    buf = x + "!"
    h = a
    h2 = a
    for _ in range(n):
        h2 = h
        h = ident(Tok(x))  # rebuilds the record h2 may still refer to  # tpyc: warning(/Result borrows from temporary/)
        set_v(a, h2.s)
        set_v(h, buf)
    print("overlap_for", len(a.s))


# nested loops: both loops' temporaries become summary slots
def overlap_nested(a: Tok, x: str, c: bool, k: bool) -> None:  # tpyc: mir(conflict /store_escape/)
    buf = x + "!"
    h = a
    h2 = a
    while c:
        h2 = h
        while k:
            h2 = h
            h = ident(Tok(x))  # inner rebuild  # tpyc: warning(/Result borrows from temporary/)
            set_v(h, buf)
        h = ident(Tok(x))  # outer rebuild  # tpyc: warning(/Result borrows from temporary/)
        set_v(a, h2.s)
    print("overlap_nested", len(a.s))


# a direct view member write through the newest record joins the older ones' views
def overlap_direct_write(a: Tok, x: str, c: bool) -> None:  # tpyc: mir(conflict /store_escape/)
    buf = x + "!"
    h = a
    h2 = a
    while c:
        h2 = h
        h = ident(Tok(x))  # tpyc: warning(/Result borrows from temporary/) warning(/lives only until the end of this statement/)
        h.s = x  # does not replace the buf an older record stores
        set_v(a, h2.s)
        h.s = buf
    print("overlap_direct_write", len(a.s))


# known false positive: the newest record is blamed for the older one's buf
# (BUGS.md#mir-summary-slot-blames-newest-record)
def overlap_blames_newest(a: Tok, x: str, c: bool) -> None:  # tpyc: mir(conflict /store_escape/)
    buf = x + "!"
    h = a
    h2 = a
    while c:
        h2 = h
        h = ident(Tok(x))  # tpyc: warning(/Result borrows from temporary/)
        set_v(a, h.s)  # h's record stores only x here  # tpyc: mir_borrows(a.s, a.s|buf|x)
        set_v(h, buf)
        print(len(h2.s))
    print("overlap_blames_newest", len(a.s))


# the rebuilding call reads the holder's last use: no holder reaches the older record after it
def last_use_at_rebuild(a: Tok, x: str, c: bool) -> None:  # tpyc: mir(conflict /scope_end/) mir_summary(known)
    buf = x + "!"
    h = a
    while c:
        h = ident(Tok(h.s))  # tpyc: warning(/Result borrows from temporary/) warning(/lives only until the end of this statement/)
        h.s = buf
    print("last_use_at_rebuild", len(a.s))


def use(t: Tok) -> int32:
    return len(t.s)


# a loop temporary nothing keeps: no summary slot, nothing to report
def temp_loop_clean(a: Tok, x: str, c: bool) -> None:  # tpyc: mir(certified)
    h = a
    while c:
        print(use(Tok(x)))
        print(len(h.s))
    print("temp_loop_clean", len(h.s))


def main() -> None:
    a = Tok("abc")
    overlap_while(a, "xy", False)
    overlap_for(a, "xy", 0)
    overlap_nested(a, "xy", False, True)
    overlap_direct_write(a, "xy", False)
    overlap_blames_newest(a, "xy", False)
    last_use_at_rebuild(a, "xy", False)
    temp_loop_clean(a, "xy", False)
