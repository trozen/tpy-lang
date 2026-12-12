# A parameter declared readonly by its callable (`@readonly`) and one spelled
# `readonly[...]` are one declaration across overloads and `@dispatch` sets:
# each section runs both spellings.
import part_dispatch
import part_overload_values
import part_overloads
from part_dispatch import P
from tpy import dispatch, readonly, int32


# A module global spelled as a variant's C++ name would be (`go__P`) keeps
# its name; the variant takes another.
@dispatch
def go(p: readonly[P]) -> int32:  # tpyc: ok
    return p.n


@dispatch
def go(p: str) -> int32:
    return len(p)


go__P = 12


# A def inside a module-level block spelled as a variant's C++ name would
# be (`go__str`) keeps its name; the variant takes another, so the set's
# call does not reach the block's def.
if True:
    def go__str(p: str) -> int32:  # tpyc: ok
        return 100
    print("dispatch block def", go("abc"), go__str("abc"))


def main() -> None:
    part_overloads.main()
    part_overload_values.main()
    part_dispatch.main()
    print("dispatch global", go__P, go(P(7)), go("ab"))


main()
