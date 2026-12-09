# A `float(...)` default is a 64-bit float at a generic slot too: at
# `T=float32` it is refused, as the explicit `f[float32](float(1.5))` is.
from tpy import float32


def f[T](x: T = float(1.5)) -> T:
    return x


def main() -> None:
    print(f[float]())
    print(f[float32]())  # tpyc: error(/Default value for 'x' is incompatible with type 'float32'/)


main()
