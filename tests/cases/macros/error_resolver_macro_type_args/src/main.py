# A resolver call with type arguments (`pick[int64](x)`) is refused as one
# with an index is (error_resolver_macro_subscript): the committed call would
# drop them (docs/MACRO_DESIGN.md "Resolver macros").
from tpy import int32, int64
from rq import pick


def target(x: int32) -> int32:
    return x + 17


def main() -> None:
    x = 1
    print(pick[int64](x))  # tpyc: error(/resolver macro 'pick' is called with a subscript; a resolver macro takes no type arguments or index/)


main()
