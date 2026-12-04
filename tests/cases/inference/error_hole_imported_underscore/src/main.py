# An imported `_` is the name it binds, not a hole: the array length refuses
# it as it refuses the name `K`.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
from dep import K as _
from tpy import Array, int32


def main() -> None:
    src: Array[int32, 3] = [1, 2, 3]
    b: Array[int32, _] = src  # tpyc: error(/Array parameter 2 must be an integer literal or int type parameter/)
    print(len(b))


main()
