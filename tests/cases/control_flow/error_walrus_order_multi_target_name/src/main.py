# A walrus in one target of a multi-target assignment storing a name another
# target binds is refused (docs/LANGUAGE_FEATURES.md "Walrus order").
def main() -> None:
    a = [0, 0, 0, 0, 0, 0, 0]
    t = 0
    # The first target binds `t`, the second target's index assigns it.
    t = a[(t := 1)] = 6  # tpyc: error(/'t' is assigned with ':=' and assigned again in the same statement/)
    print(t, a)


main()
