# `Own[_]` on a local is refused as the spelled `Own[tuple[int32, int32]]`.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
from tpy import Own


def main() -> None:
    x: Own[_] = (1, 2)  # tpyc: error(/Own\[T\] is redundant in this variable type \('Own\[tuple\[int32, int32\]\]'\)/)
    print(x)


main()
