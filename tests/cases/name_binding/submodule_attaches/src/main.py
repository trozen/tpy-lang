# Loading a submodule binds its name on the package, over what the package
# held: each read takes the last binding above it.
from late import sub
import late
import late.sub
import part_paths
import part_rebinds


def show() -> str:
    # Below the last binding, so the submodule.
    return late.sub.who()  # tpyc: ok


def main() -> None:
    # `sub` was taken before `late.sub` was loaded.
    print("before", sub.who(), "after", late.sub.who(), show())
    part_paths.main()
    part_rebinds.main()


main()
