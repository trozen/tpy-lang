# Nor at any depth: the list's only element is the `None` arm's.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
def main() -> None:
    xs: list[_ | None] = [None]  # tpyc: error(/cannot deduce '_' in 'list\[_ \| None\]' from '\[None\]'/)
    print(xs)


main()
