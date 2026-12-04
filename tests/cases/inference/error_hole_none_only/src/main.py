# `None` says nothing about the `_` of `_ | None`.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
def main() -> None:
    o: _ | None = None  # tpyc: error(/cannot deduce '_' in '_ \| None' from 'None'/)
    print(o)


main()
