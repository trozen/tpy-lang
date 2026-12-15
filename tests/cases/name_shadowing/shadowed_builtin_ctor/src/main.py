# An argument-less constructor call at an annotated slot builds what its
# callee name binds -- a module class, an import, a user def -- not the
# builtin of the same spelling. Positions and forms: part_*.py.
import part_comprehension
import part_imported
import part_loop
import part_macro
import part_unshadowed
import part_user_list
from tpy import int32


class Range:
    First: int32

    def __init__(self) -> None:
        self.First = 0


def local_class() -> int32:
    # Local slot: `Range` binds the class above, shadowing tpy's Range.
    r: Range = Range()  # tpyc: ok
    r.First = 3
    return r.First


# Module-level position.
g: Range = Range()  # tpyc: ok


def main() -> None:
    print("local_class:", local_class())
    g.First = 5
    print("module:", g.First)
    part_imported.main()
    part_comprehension.main()
    part_macro.main()
    part_user_list.main()
    part_unshadowed.main()
    part_loop.main()


main()
