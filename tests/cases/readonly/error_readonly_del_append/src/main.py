# A readonly object with `__del__` is neither moved nor copied; the text does
# not call its class `@nocopy`.
from tpy import int32, readonly


class Closes:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def __del__(self) -> None:
        print("close", self.k)


def keep(d: readonly[Closes]) -> int32:
    xs: list[Closes] = []
    xs.append(d)  # tpyc: error(/^non-copyable type 'Closes' cannot be copied into .* and this one cannot be copied: it can only be borrowed/)
    return len(xs)


def main() -> None:
    print(keep(Closes(1)))


main()
