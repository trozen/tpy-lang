# A `while` head binding a walrus and copying an owned argument in a later
# short-circuit operand keeps its refusal: the restructured head does not
# order the walrus store against the operand's copy
# (BUGS.md#cond-walrus-before-hoisted-temp).
from tpy import Own, int32


def take(s: Own[str]) -> int32:
    return len(s)


def g(k: int32) -> int32:
    return k - 1


def walk(k: int32) -> None:
    s = "hello" + str(k)
    # The copy of `s` banked into the right operand meets the walrus `n`.
    while (n := g(k)) > 0 and take(s) > 0:  # tpyc: error(/while\.mixed_walrus_temps/)
        k = n
    print("walk:", k, s)


def main() -> None:
    walk(3)


main()
