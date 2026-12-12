# A resolver may not answer a function that takes an argument by address:
# prescan reads a resolver's operands as never taken by address
# (docs/MACRO_DESIGN.md "Resolver macros"). An imported function is
# refused as a local one is (error_resolver_macro_takes_address_local).
from tpy import int32
from bumps import bump
from rq import q_bump


def main() -> None:
    x: int32 = 5
    print(q_bump(x), x)  # tpyc: error(/resolver macro 'q_bump' answered 'bump', which takes an argument by address/)


main()
