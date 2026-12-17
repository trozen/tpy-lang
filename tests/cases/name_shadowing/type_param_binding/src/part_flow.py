# Control-flow positions: a match arm, a try/finally and an @error_return
# body find the type parameter, not the module's binding.
from typing import cast
from tpy import int32, error_return, ReturnException


def T() -> int32:
    return 100


class Negative(Exception, ReturnException):
    pass


def k_limit() -> int32:
    return 1


# match arm
def matched[T](x: T, k: int32) -> T:
    match k:
        case 1:
            return cast(T, x)  # tpyc: ok
        case _:
            return x


# try/finally
def guarded[T](x: T) -> T:
    try:
        return cast(T, x)  # tpyc: ok
    finally:
        print("finally")


# @error_return
@error_return(Negative)
def checked[T](x: T) -> T:
    if k_limit() < 0:
        raise Negative()
    return cast(T, x)  # tpyc: ok


def main() -> None:
    print("match", matched(5, 1))
    got = guarded(6)
    print("try", got)
    try:
        print("error_return", checked(7))
    except Negative:
        print("error_return raised")
