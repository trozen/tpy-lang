# An assignment node a macro builds writes a classmethod's `cls`: refused
# with the diagnostic a read of `cls` as a value gets.
from writemacro import write_cls


class Example:
    @classmethod
    @write_cls
    def run(cls) -> None:  # tpyc: error(/'cls' can only be used to construct/)
        print(42)


def main() -> None:
    Example.run()


main()
