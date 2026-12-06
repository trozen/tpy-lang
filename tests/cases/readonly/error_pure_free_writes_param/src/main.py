# `@pure` makes a free function's parameters readonly, as a method's: a body
# writing one is refused where it writes.
from tpy import pure


class P:
    def __init__(self, x: int) -> None:
        self.x = x


@pure
def bump(p: P) -> int:
    p.x += 1  # tpyc: error(/^Cannot mutate readonly reference$/)
    return p.x


def main() -> None:
    p = P(1)
    print(bump(p), p.x)


main()
