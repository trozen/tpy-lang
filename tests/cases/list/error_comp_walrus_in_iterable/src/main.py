# A walrus in a list comprehension's iterable (invalid Python) is refused
# with CPython's own message, as for a generator expression.
def main() -> None:
    # The subject: the walrus sits in the iterable of the list comprehension.
    ys = [x for x in [(y := 2), 3]]  # tpyc: error(/assignment expression cannot be used in a comprehension iterable expression/)
    print(ys)


main()
