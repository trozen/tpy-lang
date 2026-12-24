# `<` on two lists is refused, though Python orders them
# (BUGS.md#list-ordering-refused).
def main() -> None:
    print([1, 2] < [1, 3])  # tpyc: error(/not yet supported/)


main()
