# An assignment node a macro builds writes an existing binding: one to a
# name the function never binds is refused, not made a new local (worded as
# an unassigned read, BUGS.md#assign-node-unbound-name-wording).
from writemacro import write_missing


@write_missing
def run() -> None:  # tpyc: error(/missing/)
    print("unreachable")


def main() -> None:
    run()


main()
