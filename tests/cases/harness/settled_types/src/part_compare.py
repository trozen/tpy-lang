# Comparison and membership operands: a literal takes the parameter of the
# method the comparison runs; two numbers no one method compares exactly
# keep their own types.
from tpy import int8, int64, float32


class Bag:
    def __contains__(self, v: int8) -> bool:
        return v == 1


def operands(x8: int8, a32: float32, k: int, t: tuple[int8, int64], s: set[float32], b: Bag) -> None:
    # the narrow method iff the literal is exact there, else NUMBERS
    print("cmp_int8", x8 < 6, x8 < 300)  # tpyc: settled(6: int8) settled(300: int32)
    # `<`: clang refuses `==` against a literal float32 cannot hold
    # (BUGS.md#float32-float-literal-compare-clang-literal-range)
    print("cmp_float32", a32 == 0.5, a32 < 0.1)  # tpyc: settled(0.5: float32) settled(0.1: float)
    # a chained middle enters both comparisons
    print("cmp_chain", k < 5, x8 < 7 < k)  # tpyc: settled(5: int) settled(7: int & int8)
    # a tuple compares element by element
    print("cmp_tuple", t == (3, 4))  # tpyc: settled(3: int8) settled(4: int64)
    # a tuple-literal haystack: the needle once per element
    print("in_tuple", 9 in (x8, k))  # tpyc: settled(9: int & int8)
    # `__contains__`'s parameter; `in range` iterates
    print("in_method", 0.1 in s, 2 in b, 10 in range(20))  # tpyc: settled(0.1: float32) settled(2: int8) settled(10: int32) settled(20: int32)


def matrix(x8: int8, x64: int64, k: int, a32: float32, f: float,
           s: set[float32]) -> None:
    # exact / inexact over fixed ints, int, float32 and float
    print("m_int64", x64 == 9007199254740993, x64 < 3)  # tpyc: settled(9007199254740993: int64) settled(3: int64)
    print("m_bigint", k == 9007199254740993, k > 2.5)  # tpyc: settled(9007199254740993: int) settled(2.5: float)
    print("m_float32", a32 < 2.25, a32 < 1.0000000596046448)  # tpyc: settled(2.25: float32) settled(1.0000000596046448: float)
    print("m_float", f == 1, f < 16777217)  # tpyc: settled(1: float) settled(16777217: float)
    # the needle at `__contains__`'s parameter, whatever the lookup gives
    s.add(0.1)  # tpyc: settled(0.1: float32)
    print("m_lookup", 0.1 in s)  # tpyc: settled(0.1: float32)


def main() -> None:
    operands(1, 1.5, 2, (3, 4), {0.5}, Bag())
    matrix(1, 2, 3, 1.5, 2.5, {0.5})
