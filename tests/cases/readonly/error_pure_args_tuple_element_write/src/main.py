# A `@pure` function's `*args` element that is a tuple holding a record stays
# readonly, as a fixed `tuple[Box, int32]` parameter does: a write through
# its record element is refused (LANGUAGE_FEATURES.md "Decorators", `@pure`).
from tpy import int32, pure


class Box:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


@pure
def bump_all(*args: tuple[Box, int32]) -> int32:
    for t in args:
        t[0].n = 99  # tpyc: error(/^Cannot mutate readonly reference$/)
    return 1


def main() -> None:
    b = Box(1)
    print(bump_all((b, 2)), b.n)


main()
