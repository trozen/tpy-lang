# A named readonly @nocopy Optional tuple element returned whole has no copy
# and is never given away (LANGUAGE_FEATURES.md "Readonly locals").
from tpy import Own, int32, nocopy, readonly


@nocopy
class N:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def f(t: tuple[Own[readonly[N]] | None, int32]
      ) -> tuple[Own[readonly[N]] | None, int32]:
    return t  # tpyc: error(/cannot copy non-copyable type 'N \| None' into owned storage \(tuple element 0\) \(a readonly object is never given away/)


def main() -> None:
    a, n = f((N(1), 2))
    print(n)


main()
