# Every local form declared ahead of the block that binds it has a C++
# spelling, in if arms and loops, at every position a body can hold one.
import sys
import part_records
import part_bindings
import part_positions
import part_alias
import part_placeholders
import part_shadow
from part_placeholders import Noisy

# A module global of a ValueType declared ahead of its initializer: its
# placeholder runs the side-effect-free `__init__` (`Noisy G_NOISY{};`).
G_NOISY = Noisy(100)


def main() -> None:
    c = len(sys.argv) < 5
    # every section runs both arms
    for arm in [c, not c]:
        print("== c", arm)
        part_records.main(arm)
        part_bindings.main(arm)
        part_positions.main(arm)
        part_placeholders.main(arm)
        part_shadow.main(arm)
    part_alias.main()
    print("global", G_NOISY.n)


main()
