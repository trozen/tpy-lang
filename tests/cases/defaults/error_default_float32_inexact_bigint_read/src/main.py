# A float32 of an int Final read whose two roundings differ is no constant,
# as the literal is not (an exact value read the same way folds).
from typing import Final
from tpy import float32

N: Final[int] = 1152921573326323713


def f(x: float32 = float32(N)) -> float32:  # tpyc: error(/must be a constant expression/)
    return x


def main() -> None:
    print(f())


main()
