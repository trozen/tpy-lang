# A plain while head with a walrus first binding its name in a held `or`
# operand is refused, not a crash (BUGS.md#while-walrus-held-operand-refused).
from tpy import int32


def mk(n: int32) -> str:
    return "a" * n


def check(n: int32) -> int32:
    while n >= 0 and len((s := mk(n)) or "zz") > 31:  # tpyc: error(/while\.mixed_walrus_temps/)
        return n
    return 0


def main() -> None:
    print(check(32))


main()
