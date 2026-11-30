# A `with ... as` target of a `T | None` `__enter__` result is refused, as its
# concrete twin is (BUGS.md#optional-with-target-refused).
class Cm[T]:
    def __init__(self, v: T) -> None:
        self.v = v

    def __enter__(self) -> T | None:
        return self.v

    def __exit__(self, a, b, c) -> None:
        pass


def entered[T](v: T) -> bool:
    with Cm(v) as r:  # tpyc: error(/stmt.with/)
        return r is None


def main() -> None:
    print(entered(1))


main()
