# Generators of a two-module import cycle: frame close is decided once for the
# whole cycle, and an abandoned frame runs its `finally`. (A frame holding a
# cycle peer's generator is out of reach: BUGS.md#cycle-member-header-completeness.)
import part_outer


def main() -> None:
    part_outer.main()


main()
