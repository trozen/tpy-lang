# A builtin's name that the module assigns is a variable like any other to `print`: the first
# argument is its value from before the call that changes it.
len = 1


def change() -> int:
    global len
    len = 2
    return 3


def main() -> None:
    # `len` is held in a variable: `change` runs before it is written.
    print(len, change(), len)


main()
print(len, change(), len)
