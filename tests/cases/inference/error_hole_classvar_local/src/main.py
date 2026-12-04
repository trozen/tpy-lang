# `ClassVar[_]` outside a class is refused as the spelled `ClassVar[int32]`.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
from typing import ClassVar


def main() -> None:
    y: ClassVar[_] = 4  # tpyc: error(/Type mismatch in variable 'y': expected ClassVar\[int32\], got int/)
    print(y)


main()
