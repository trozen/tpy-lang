# A subscript target reading the walrus of the value is refused: targets are not
# ordered against the value (docs/LANGUAGE_FEATURES.md "Walrus order").
def main() -> None:
    a = [0, 0, 0]
    i = 0
    # The target `a[i]` reads the `i` the value assigns.
    v = a[i] = (i := 2)  # tpyc: error(/'i' is assigned with ':=' and used in the same statement/)
    print(v, a)


main()
