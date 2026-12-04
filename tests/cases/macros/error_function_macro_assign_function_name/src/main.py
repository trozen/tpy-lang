# An assignment node a macro builds writes an existing variable: one to the
# name of a nested function is refused, as a read of it as a value is, at
# the target's line.
from writemacro import call_to_assign


@call_to_assign
def run() -> None:
    def inner() -> None:
        print("inner")
    print(
        inner,  # tpyc: error(/'inner' is not a variable/)
        1,
    )


def main() -> None:
    run()


main()
