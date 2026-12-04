# A `cast()` target is a type no value deduces: an unbound `_` is refused.
from typing import cast


def main() -> None:
    n = 1
    m = cast(_, n)  # tpyc: error(/'_' needs a value to deduce its type from, and a cast\(\) target has none/)
    print(m)


main()
