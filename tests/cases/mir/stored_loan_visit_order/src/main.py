# MIR dependencies over loops whose stored-loan entry is seeded only round the
# back edge: the verdict is the same whatever order the blocks are visited in.
# Every loop is called with its condition false: a pass round it would read a
# record whose scope ended. Calls, fills and returns are in part_calls; loop
# temporaries rebuilt while a holder refers to the previous record in
# part_overlap and part_positions; literals in part_static; dead branches in
# part_dead.
import part_calls
import part_dead
import part_overlap
import part_positions
import part_static
from fixtures import R, Tok, id_r, set_v


# free function: `p` may reach `local`, whose scope ends with the `if`; the
# entry `p.s` reads is seeded by `bad.s = x` only on a later pass round the loop
def seeded_round_loop(a: Tok, add: bool, x: str, c: bool, d: bool) -> None:  # tpyc: mir(conflict /scope_end/)
    bad = a
    if add:
        local = Tok(x)
        bad = local  # tpyc: mir_borrows(bad, local)
    p = a
    while c:
        if d:
            print(len(p.s))  # reads an entry seeded only round the loop
            bad.s = x
            continue
        p = bad  # tpyc: mir_borrows(p, a|local)
    print("seeded_round_loop", len(p.s))


# free function: the write variant -- `p.v = s3` writes an entry seeded round the loop
def write_round_loop(flag: bool, cond: bool, s1: str, s2: str, s3: str) -> None:  # tpyc: mir(conflict /scope_end/)
    r2 = R(s2)
    p = r2
    while True:
        p = id_r(R(s1))  # tpyc: warning(/Result borrows from temporary argument/)
        break
    while cond:
        if flag:
            p.v = s3  # writes an entry seeded only round the loop  # tpyc: mir_borrows(r2.v, s2|s3)
            continue
        p = r2
    print("write_round_loop", len(r2.v))


# free function: the same loop with no record whose scope ends stays covered
def no_dead_record(a: Tok, b: Tok, x: str, c: bool, d: bool) -> None:  # tpyc: mir(certified)
    p = a
    while c:
        if d:
            print(len(p.s))
            b.s = x
            continue
        p = b
    print("no_dead_record", len(p.s))


# free function: no write ever reseeds the entry of the record whose scope
# ended; the region exit keeps the entry, so `p` keeps it: the conflict is
# recorded (mir.txt) but no warning is printed
# (BUGS.md#block-local-borrow-outlives-block)
def never_reseeded(a: Tok, add: bool, x: str, c: bool) -> None:  # tpyc: mir(conflict /scope_end/)
    bad = a
    if add:
        local = Tok(x)
        bad = local
    p = a
    while c:
        print(len(p.s))
        p = bad
    print("never_reseeded", len(p.s))


# free function: the loop stores the view `p` reads from the record whose
# scope ended into `a`, so `buf` may escape through `a.s`
def escape_through_ended_record(a: Tok, add: bool, x: str, c: bool, d: bool) -> None:  # tpyc: mir(conflict /store_escape/) mir_summary(opaque /body's storage/)
    buf = x + "!"
    bad = a
    if add:
        local = Tok(buf)
        bad = local
    p = a
    while c:
        if d:
            set_v(a, p.s)  # p may reach local, whose s views buf
            bad.s = x
            continue
        p = bad
    print("escape_through_ended_record", len(a.s))


def main() -> None:
    a = Tok("abc")
    b = Tok("de")
    seeded_round_loop(a, True, "xyz", False, True)
    write_round_loop(True, False, "a", "bb", "ccc")
    no_dead_record(a, b, "xyzw", False, True)
    never_reseeded(a, True, "q", False)
    escape_through_ended_record(a, True, "q", False, True)
    part_calls.main()
    part_overlap.main()
    part_positions.main()
    part_static.main()
    part_dead.main()


main()
