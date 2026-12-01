# Every spelling of a binding behaves as its TPy twin: membership through a
# binding `__contains__`, and an `Own[T]` argument of a binding.
# Parts: owned arguments, membership, a pinned needle, the narrowing a
# `@pure` membership test keeps.
from part_own import main as own_main
from part_contains import main as contains_main
from part_pin_needle import main as pin_needle_main
from part_narrowing import main as narrowing_main


def main() -> None:
    own_main()
    contains_main()
    pin_needle_main()
    narrowing_main()


main()
