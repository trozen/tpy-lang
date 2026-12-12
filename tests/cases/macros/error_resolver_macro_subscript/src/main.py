# A resolver call with a subscript (`pick[side()](1)`, `pick[int64](x)`) is
# refused: CPython subscripts the decorated function, which the committed
# call would drop (docs/MACRO_DESIGN.md "Resolver macros").
from tpy import int32
from rq import pick


def side() -> int32:
    return 0


def target(x: int32) -> int32:
    return x + 17


def main() -> None:
    print(pick[side()](1))  # tpyc: error(/resolver macro 'pick' is called with a subscript; a resolver macro takes no type arguments or index/)


main()
