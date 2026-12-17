# A `@dynamic` protocol local, reseat, global or argument aliases an object it
# does not own and owns only a fresh value or a value type's copy.
from fixtures import Dog, Shape, Sq
import part_args
import part_basic
import part_blocks


def main() -> None:
    part_basic.main()
    part_blocks.main()
    part_args.main()


main()

# module global: the global aliases the module's object.
G = Sq(2)
D = Dog(3)
# The rebind warning has no loop here (BUGS.md#dyn-global-alias-warns-loop-rebind).
S: Shape = G  # tpyc: warning(/'S' will not keep the object it was given/)
S.grow()
print("module_global", S.area(), G.s)
T: Shape = D  # tpyc: warning(/'T' will not keep the object it was given/)
T.grow()
print("module_global", T.area(), D.s)
