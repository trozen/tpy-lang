# A readonly union argument at a plain union parameter is refused: the
# callee may write the member it receives.
# Rule: docs/LANGUAGE_FEATURES.md "Union/Optional" (a `readonly[A | B]`
# argument at a plain `A | B` parameter).
from tpy import int32, readonly


class A:
    n: int32

    def __init__(self) -> None:
        self.n = 1


class B:
    n: int32

    def __init__(self) -> None:
        self.n = 2


def bump(x: A | B) -> None:
    if isinstance(x, A):
        x.n += 1


def run(v: readonly[A | B]) -> None:
    bump(v)  # tpyc: error(/Cannot pass readonly/)


def main() -> None:
    run(A())


main()
