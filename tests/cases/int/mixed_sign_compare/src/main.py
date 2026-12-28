# Fixed-width integers of different signs compare without a warning: as written
# where one type has every value of the other, else after a cast.
from tpy import int32, uint32, int64, uint64


def same_rank(a: int32, b: uint32) -> bool:
    return a < int64(b)  # tpyc: ok


def diff_rank_signed_smaller(a: int32, b: uint64) -> bool:
    # No fixed type has every value of both; `int` does.
    return a < int(b)  # tpyc: ok


def diff_rank_unsigned_smaller(a: int64, b: uint32) -> bool:
    # int64 has every uint32.
    return a < b  # tpyc: ok


def equality_too(a: int32, b: uint32) -> bool:
    return a == int64(b)  # tpyc: ok


def same_sign_signed(a: int32, b: int32) -> bool:
    return a < b  # tpyc: ok


def same_sign_unsigned(a: uint32, b: uint32) -> bool:
    return a < b  # tpyc: ok


# A literal-seeded local compares at the type its stores give, decided after
# the comparison is read: `k` is int64, which has every uint32.
def literal_seed(limit: uint32) -> int64:
    k = 0
    while k < limit:  # tpyc: ok
        k = k + int64(1)
    return k


def main() -> None:
    print(same_rank(-1, uint32(1)))
    print(diff_rank_signed_smaller(int32(0), uint64(1)))
    print(diff_rank_unsigned_smaller(int64(0), uint32(1)))
    print(equality_too(int32(0), uint32(0)))
    print(same_sign_signed(1, 2))
    print(same_sign_unsigned(uint32(1), uint32(2)))
    print(literal_seed(3))


main()
