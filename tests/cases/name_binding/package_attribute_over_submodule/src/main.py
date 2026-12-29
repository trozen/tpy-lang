# `from pkg import sub` and `pkg.sub` mean what the package holds under `sub`,
# not the submodule file of that name, however the package came to hold it.
import own
import own.sub as view
from own import sub, twice  # tpyc: ok
import part_objects
import part_positions
import part_sources


def main() -> None:
    # The function `own` took from its submodule `own.sub`.
    print("from", sub(), "dotted", own.sub(), "as", view(), "in package", twice())
    part_objects.main()
    part_sources.main()
    part_positions.main()


main()
