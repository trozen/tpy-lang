# A `@pure` function's `*args` elements are readonly as its fixed parameters
# are (LANGUAGE_FEATURES.md "Decorators", `@pure`).
from tpy import pure


class P:
    def __init__(self, x: int) -> None:
        self.x = x


@pure
def bump_all(*ps: P) -> int:
    ps[0].x += 1  # tpyc: error(/^Cannot mutate readonly reference$/)
    return ps[0].x


def main() -> None:
    p = P(1)
    print(bump_all(p), p.x)


main()
