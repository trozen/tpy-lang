# An assignment alias is evaluated at once, so it cannot name an alias
# declared after it (CPython raises NameError), even one a `type` statement
# before it names.
type Trigger = list[Late]
Value = Trigger | Late  # tpyc: error(/references unknown type 'Late'/)
type Late = str


def main() -> None:
    v: Value = ["a"]
    print(v)


main()
