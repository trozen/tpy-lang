# Final[float32] with arithmetic between Finals and literals.
# Mirrors final_float_arith to exercise the constexpr path of
# truediv_f32 / floordiv_f32 / fmod_f32.
from typing import Final
from tpy import float32

A: Final[float32] = float32(1.5)
B: Final[float32] = float32(2.5)
SUM: Final[float32] = A + B
DIFF: Final[float32] = A - B
PROD: Final[float32] = A * B
QUOT: Final[float32] = A / B
FLR: Final[float32] = A // B
MODR: Final[float32] = A % B
# The remainder is exact while compiling, as it is at run time.
ONE: Final[float32] = float32(1.0)
TENTH: Final[float32] = float32(0.1)
BIG: Final[float32] = float32(1e30)
SEVEN: Final[float32] = float32(7.0)
MOD_BELOW: Final[float32] = ONE % TENTH  # the rounded quotient is 10, the true one below it
MOD_BIG: Final[float32] = BIG % SEVEN  # the quotient does not fit into 64 bits
MOD_SIGN: Final[float32] = -ONE % TENTH  # the sign of the divisor

def mod(a: float32, b: float32) -> float32:
    return a % b

def main() -> None:
    print(SUM, DIFF, PROD)
    print(QUOT, FLR, MODR)
    print(MOD_BELOW, MOD_BIG, MOD_SIGN)
    print(mod(ONE, TENTH), mod(BIG, SEVEN), mod(-ONE, TENTH))

main()
