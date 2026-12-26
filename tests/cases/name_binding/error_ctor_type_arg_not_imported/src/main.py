# A type argument of a constructor call that names no type is refused, not
# dropped with the type taken from the values.
def main() -> None:
    xs = list[int32]([1, 2])  # tpyc: error(/'int32' requires: from tpy import int32/)
    print(xs)


main()
