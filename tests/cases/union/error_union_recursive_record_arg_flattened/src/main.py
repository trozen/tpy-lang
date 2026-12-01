# `Pair[Expr | None]` with field `v: A | bool` flattens the optional, so no container
# indirects `Expr` (LANGUAGE_FEATURES.md "Recursive type aliases").
from tpy import int32


class Pair[A]:
    v: A | bool


type Expr = int32 | Pair[Expr | None]  # tpyc: error(/direct recursion in type alias 'Expr'/)


def main() -> None:
    print(1)


main()
