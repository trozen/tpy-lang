# A tuple unpack target binds and rebinds as its scalar twin `p = t[i]`, in
# function bodies (the parts) and module-level blocks (here).
from fixtures import P
import part_function
import part_positions
import part_mir

part_function.main()
part_positions.main()
part_mir.main()

T0 = (P(1), 5)
Q0 = P(2)
PAIRS = [(P(10), 1), (P(20), 2)]
flag = len(PAIRS) > 0

# module-level `if`: unpack, write through, rebind, write through
if flag:
    mp, mn = T0  # tpyc: ok
    mp.x += 10  # writes T0[0]
    mp = Q0  # tpyc: ok
    mp.x += 100  # writes Q0
    print("mod_if", T0[0].x, Q0.x, mn)

# module-level `for`: the head target rebinds inside the body
for fp, fn in PAIRS:  # tpyc: ok
    fp.x += fn  # writes the list's element
    fp = Q0  # tpyc: ok
    fp.x += 1
print("mod_for", PAIRS[0][0].x, PAIRS[1][0].x, Q0.x)

if flag:
    # a def inside a module-level block: unpack, then rebind the target. It
    # keeps the module-init lowering and compiles, while its scalar twin is
    # refused here (BUGS.md#module-block-def-rebind-refused). A def nested
    # two deep is not covered: sema refuses a def inside a nested def.
    def nested_unpack() -> None:
        q = P(2)
        t = (P(1), 5)
        p, n = t  # tpyc: ok
        p.x += 3  # writes t[0]
        p = q  # tpyc: ok
        p.x += 20  # writes q
        print("nested_unpack", p.x, t[0].x, q.x, n)

    nested_unpack()

    # a repeated target in a def inside a module-level block: the last
    # element wins
    def nested_repeat() -> None:
        t = (P(1), P(2))
        p, p = t  # tpyc: ok
        p.x += 10  # writes t[1]
        print("nested_repeat", t[0].x, t[1].x, p.x)

    nested_repeat()
