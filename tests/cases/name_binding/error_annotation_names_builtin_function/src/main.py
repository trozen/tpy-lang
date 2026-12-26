# A builtin that is a function is no type, as a module's own function is none.
# A documented restriction: CPython evaluates the annotation and runs it.
def f(xs: list[print]) -> None:  # tpyc: error(/'print' is a builtin function here, not a type/)
    print(xs)


print("done")
