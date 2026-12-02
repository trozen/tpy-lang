# An `and`-narrowing while head with a walrus first binding its name in a
# held `or` operand: the narrowing arm runs the while-head admission check
# (BUGS.md#while-walrus-held-operand-refused).
from tpy import int32


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


class B:
    def __init__(self, n: int32) -> None:
        self.n = n


def mk(n: int32) -> str:
    return "a" * n


def check(u: A | B, n: int32) -> int32:
    while isinstance(u, A) and len((s := mk(n)) or "zz") > 31:  # tpyc: error(/while\.mixed_walrus_temps/)
        return n
    return 0


def main() -> None:
    print(check(B(1), 32))


main()
