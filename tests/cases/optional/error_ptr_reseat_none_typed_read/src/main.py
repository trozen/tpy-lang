# A pointer local reseated from a None-typed read that is not the literal is
# refused, never folded to the null pointer, which would drop the read's
# evaluation (BUGS.md#ptr-reseat-none-typed-read-rejects).
from tpy import int32


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


def index() -> int32:
    print("index")
    return 0


def run(xs: list[None]) -> None:
    x: A | None = None
    x = xs[index()]  # tpyc: error(/reseat\.borrow_source/)
    print(x is None)


def main() -> None:
    run([None])


main()
