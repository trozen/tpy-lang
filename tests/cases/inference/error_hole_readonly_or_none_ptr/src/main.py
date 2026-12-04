# `readonly[_] | None` filled with a pointer is refused as the spelled
# `readonly[Ptr[int32]] | None` is on a local.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
from tpy import Ptr, int32, readonly


def main() -> None:
    p: Ptr[int32] = None
    x: readonly[_] | None = p  # tpyc: error(/readonly\[Ptr\[int32\]\] cannot be used as a variable type/)
    print(x is None)


main()
