# str defines no __bool__ (CPython's has none), so a str is not Truthy: a
# Truthy parameter refuses it. bool(s) and `if s:` still test its length.
from tpy import Truthy


def needs(x: Truthy) -> bool:
    return x.__bool__()


def main() -> None:
    s: str = "a"
    print(needs(s))  # tpyc: error(/Type str does not conform to protocol Truthy/)


main()
