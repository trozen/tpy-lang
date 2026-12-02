# An or-chain narrowing while head with a first-binding walrus in a held
# `or` operand over an `@error_return` call: the narrowing arms run the
# while-head admission check too (BUGS.md#while-walrus-held-operand-refused).
from tpy import int32, error_return, ReturnException


class E(Exception, ReturnException):
    pass


@error_return(E)
def er(n: int32) -> int32:
    print("er", n)
    return n


@error_return(E)
def or_s(u: int32 | str, n: int32) -> int32:
    while isinstance(u, str) or ((y := er(n)) or 5) > 3:  # tpyc: error(/while\.mixed_walrus_temps/)
        n -= 1
        if n < 0:
            break
    return n


def main() -> None:
    try:
        print(or_s(5, 2))
    except E:
        print("err")


main()
