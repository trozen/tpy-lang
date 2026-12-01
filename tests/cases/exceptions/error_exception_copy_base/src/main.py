# A raised exception is copied, so an exception class must be copyable
# (docs/EXCEPTION_DESIGN.md "Copy-Constructibility Constraint"): one
# whose base defines __del__ is refused, naming the base.


class Guard:
    def __del__(self) -> None:
        pass


class Guarded(Exception, Guard):  # tpyc: error(/Exception class 'Guarded' cannot be copied: base 'Guard' is non-copyable; exceptions must be copyable/)
    pass


def main() -> None:
    try:
        raise Guarded("x")
    except Guarded:
        print("caught")


main()
