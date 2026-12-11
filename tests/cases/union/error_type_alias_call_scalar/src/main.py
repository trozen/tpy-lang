# Calling a scalar type alias is the not-callable error (CPython: TypeError);
# the hint names the class to import under the alias's name.
from tpy import int32

type Num = int32


def main() -> None:
    # The call of the scalar alias.
    print(Num(4))  # tpyc: error(/Type alias 'Num' is not callable.*from tpy import int32 as Num/)


main()
