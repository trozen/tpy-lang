# `print` is the builtin where the only assignment of it is in an arm that never runs.
if False:
    print = 5

print("before")


def f() -> None:
    print("in a function")


f()
