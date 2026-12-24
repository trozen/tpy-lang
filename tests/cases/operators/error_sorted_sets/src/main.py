# Sorting a list of sets is refused, though Python accepts it
# (BUGS.md#sorted-of-sets-refused).
from tpy import int32


def main() -> None:
    xs: list[set[int32]] = [{2, 3}, {1}]
    print(len(sorted(xs)))  # tpyc: error(/does not satisfy/)


main()
