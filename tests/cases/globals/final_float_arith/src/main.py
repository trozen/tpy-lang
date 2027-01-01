# Final[float] with arithmetic between Finals and literals.
# Float helpers (truediv/floordiv/fmod) are constexpr, so compile-time
# div-by-zero becomes a C++ compile error (same as the int path).
from typing import Final

A: Final[float] = 1.5
B: Final[float] = 2.5
SUM: Final[float] = A + B
DIFF: Final[float] = A - B
PROD: Final[float] = A * B
QUOT: Final[float] = A / B
FLR: Final[float] = A // B
MODR: Final[float] = A % B
# The remainder is exact while compiling, as it is at run time.
ONE: Final[float] = 1.0
TENTH: Final[float] = 0.1
BIG: Final[float] = 1e300
SEVEN: Final[float] = 7.0
MOD_BELOW: Final[float] = ONE % TENTH  # the rounded quotient is 10, the true one below it
MOD_BIG: Final[float] = BIG % SEVEN  # the quotient does not fit into 64 bits
MOD_SIGN: Final[float] = -ONE % TENTH  # the sign of the divisor

def mod(a: float, b: float) -> float:
    return a % b

def main() -> None:
    print(SUM, DIFF, PROD)
    print(QUOT, FLR, MODR)
    print(MOD_BELOW, MOD_BIG, MOD_SIGN)
    print(mod(ONE, TENTH), mod(BIG, SEVEN), mod(-ONE, TENTH))

main()
