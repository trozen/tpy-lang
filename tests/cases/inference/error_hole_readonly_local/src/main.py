# `readonly[_]` over a list is refused as the spelled `readonly[list[int32]]`.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
from tpy import readonly


def main() -> None:
    x: readonly[_] = [1, 2]  # tpyc: error(/readonly\[list\[int32\]\] cannot be used as a variable type/)
    print(x)


main()
