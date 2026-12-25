# The settled types under default_int=int64: an unannotated literal and a
# walrus first binding take the default width, a wider literal its own.


def walrus(v: int) -> None:
    # the walrus value at the default width, as the plain binding beside it
    y = (c := 2147483648)  # tpyc: settled(2147483648: int64)
    z = 7  # tpyc: settled(7: int64)
    print("w_default", y, c, z)
    # a literal too wide for the default keeps its own type
    big = (d := 9223372036854775808)  # tpyc: settled(9223372036854775808: int) warning(/outside default int64 range/)
    print("w_wide", big, d, v > (e := 3) > 0)  # tpyc: settled(3: int64) settled(0: int64)


def main() -> None:
    walrus(10)


main()
