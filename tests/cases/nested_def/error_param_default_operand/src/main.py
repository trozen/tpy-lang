# A nested def's default is judged as any default, though no call reads it:
# unary minus on an unsigned constructor is refused in the analyzer's words.
from tpy import int32, uint32


def main() -> None:
    def inner(x: int32 = -uint32(5)) -> int32:  # tpyc: error(/Invalid operand type for unary '-': uint32/)
        return x
    print(inner(1))


main()
