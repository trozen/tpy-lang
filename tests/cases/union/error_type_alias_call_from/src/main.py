# Calling a from-imported scalar type alias is the not-callable error.
from defs import Num


def main() -> None:
    # The call of the imported alias.
    print(Num(4))  # tpyc: error(/Type alias 'Num' is not callable.*from tpy import int32 as Num/)


main()
