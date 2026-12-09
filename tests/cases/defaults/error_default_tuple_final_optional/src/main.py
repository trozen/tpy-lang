# Error: a Final tuple as an `Optional` tuple parameter's default is refused as
# its explicit argument `f(K)` is (BUGS.md#value-tuple-at-optional-tuple-param-rejects).
from typing import Final
from tpy import int32

K: Final[tuple[int32, int32]] = (7, 4)


def f(x: tuple[int32, int32] | None = K) -> None:  # tpyc: error(/not yet supported by C\+\+ code generation \(default:call.arg_shape.optional\)/)
    print(x)


def main() -> None:
    f()


main()
