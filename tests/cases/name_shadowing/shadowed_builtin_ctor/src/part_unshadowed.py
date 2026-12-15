# Inverse: where `list` / `Array` bind the builtins, the argument-less
# constructor at an annotated slot still builds the empty builtin, also
# through an alias of the import. The Arrays are only constructed:
# CPython's stub cannot size `Array()`.
from tpy import Array, int32
from tpy import Array as Arr


def main() -> None:
    xs: list[int32] = list()  # tpyc: ok
    xs.append(9)
    a: Array[int32, 3] = Array()  # tpyc: ok
    print("unshadowed:", xs)
    # Aliased factory: `Arr` binds tpy's Array.
    b: Array[int32, 3] = Arr()  # tpyc: ok
    print("unshadowed alias: built")
