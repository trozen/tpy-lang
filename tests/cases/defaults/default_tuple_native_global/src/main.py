# A tuple Final bound to a native global, read through its module by a
# parameter default and its keyword fill: the bound symbol, as the explicit
# argument reads it.
from tpy import int32
import binding
from binding import K as actual_pair


def f(x: tuple[int32, int32] = binding.K, y: int32 = 0) -> int32:  # tpyc: ok
    return x[0] * 10 + x[1] + y


def main() -> None:
    print(f(), f(y=1), "twin", f(actual_pair), f(binding.K, 1))  # tpyc: ok


main()
