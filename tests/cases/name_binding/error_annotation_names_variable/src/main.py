# A module-level variable is no type, also where a builtin has its name.
list = [1]


def f(xs: list[int]) -> None:  # tpyc: error(/'list' is a module variable here, not a type/)
    print(xs)


f([1])
