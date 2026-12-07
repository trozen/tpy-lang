# A tuple-literal unpack whose second element reads the first one's walrus is
# refused (docs/LANGUAGE_FEATURES.md "Walrus order").
def main() -> None:
    x = 1
    # The second element reads the `x` the first assigns.
    a, b = (x := 7), x  # tpyc: error(/'x' is assigned with ':=' and used in the same statement/)
    print(a, b)


main()
