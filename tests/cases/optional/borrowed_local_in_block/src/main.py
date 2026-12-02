# A borrowed pointer-form Optional local (a lent `Rec | None`) first bound
# inside a block binds there, as at top level.
from fixtures import M, Rec, head
import part_positions
import part_shapes
import part_generic
import part_tuples


def top_level(m: M) -> None:
    # the straight-line twin every block section renders like
    hi = m.first()  # tpyc: ok
    if hi is not None:
        hi.n = 9
    print("top_level", head(m))


def in_if(m: M, k: int) -> None:
    if k > 0:
        hi = m.first()  # tpyc: ok
        if hi is not None:
            hi.n = 2
    print("if", head(m))


def in_for(ms: list[M]) -> None:
    for m in ms:
        hi = m.first()  # tpyc: ok
        if hi is not None:
            hi.n += 10
    print("for", head(ms[0]), head(ms[1]))


def in_while(m: M) -> None:
    i = 0
    while i < 2:
        hi = m.first()  # tpyc: ok
        if hi is not None:
            hi.n += 1
        i += 1
    print("while", head(m))


def mutate_after_bind(m: M, k: int) -> None:
    if k > 0:
        hi = m.first()  # tpyc: ok
        # the owner's element changes after the binding; the local sees it
        m.items[0].n = 40
        if hi is not None:
            print("mutate_after_bind local", hi.n)
            hi.n = 41
    print("mutate_after_bind owner", head(m))


def escape_if(m: M, k: int) -> None:
    outer: Rec | None = None
    if k > 0:
        hi = m.first()  # tpyc: ok
        outer = hi
    if outer is not None:
        outer.n = 8
    print("escape_if", head(m))


def main() -> None:
    top_level(M())
    in_if(M(), 1)
    in_for([M(1), M(2)])
    in_while(M(5))
    mutate_after_bind(M(), 1)
    escape_if(M(), 1)
    part_positions.main()
    part_shapes.main()
    part_generic.main()
    part_tuples.main()


main()

# module-level block: the binding lands in the module initializer
mod_m = M(3)
if len(mod_m.items) > 0:
    mod_hi = mod_m.first()  # tpyc: ok
    if mod_hi is not None:
        mod_hi.n = 30
print("module_if", head(mod_m))
