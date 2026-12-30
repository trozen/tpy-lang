# `*xs` hands its container on as it is: a list of `B | None` holds no `A | None`
# for the pack (BUGS.md#subclass-optional-at-base-optional-refused).
class A:
    n: int

    def __init__(self, n: int):
        self.n = n


class B(A):
    pass


def pack(*vs: A | None) -> None:
    print(len(vs))


def f(xs: list[B | None]) -> None:
    pack(*xs)  # tpyc: error(/Type mismatch in \*args \(unpacked element\): expected A \| None, got B \| None/)


def main() -> None:
    f([B(1), None])


main()
