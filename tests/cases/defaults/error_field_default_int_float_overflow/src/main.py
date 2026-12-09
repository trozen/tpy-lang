# An int past every double at a `float` field default has no float value
# (CPython keeps the int), so it is no constant there: refused.
class C:
    x: float = 10**400  # tpyc: error(/Default field value must be a constant expression/)

    def __init__(self) -> None:
        pass


def main() -> None:
    print(C().x)


main()
