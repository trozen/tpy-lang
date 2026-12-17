# A generic parameter defaulting to its type's default value: `None` as the
# default and `make_default()` in the body (a `T()` default is refused).
from typing import Final
from tpy import Default, int32, make_default, ValueType
import part_reference_t

K: Final[int32] = 7


class Noisy(ValueType):
    n: int32

    def __init__(self, n: int32 = K) -> None:
        print("noisy init", n)
        self.n = n


class NoisyHeir(Noisy, ValueType):
    pass


def or_default[T: Default](x: T | None = None) -> T:
    # the omitted argument is the type's default value
    if x is None:
        return make_default()
    return x

def main() -> None:
    a: int32 = or_default[int32]()
    print(a)

    b: str = or_default[str]()
    print(b)
    print(len(b))

    c: bool = or_default[bool]()
    print(c)

    d: int32 = or_default[int32](42)
    print(d)

    # T inferred from arg
    e: int32 = or_default(42)
    print(e)

    # a ValueType heir's default value runs the inherited `__init__` with its
    # defaults
    f = or_default[NoisyHeir]()  # tpyc: ok
    print(f.n)

    part_reference_t.main()

main()
